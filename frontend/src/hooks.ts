import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "./api";

const TERMINAL = new Set([
  "APPROVED",
  "REJECTED",
  "FAILED",
  "SUCCEEDED",
  "SUCCEEDED_NO_ACTION",
  "CANCELLED",
  "EXPIRED",
  "BUDGET_EXHAUSTED",
  "STEP_LIMIT_REACHED",
]);

export function useLoad<T>(loader: () => Promise<T>, dependencies: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async ({ background = false }: { background?: boolean } = {}) => {
    if (!background) setLoading(true);
    try {
      setData(await loader());
      setError(null);
    } catch (value) {
      // A transient polling failure must not replace an already rendered page
      // with the compact error/loading state and collapse its scroll range.
      if (!background) setError(value as ApiError);
    } finally {
      if (!background) setLoading(false);
    }
  }, dependencies);
  useEffect(() => {
    void load();
  }, [load]);
  return { data, error, loading, reload: load };
}

export function useTaskPolling<T extends { task: { status: string } }>(
  loader: () => Promise<T>,
  dependencies: unknown[] = [],
) {
  const state = useLoad(loader, dependencies);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (!state.data || TERMINAL.has(state.data.task.status)) return undefined;
    let attempts = 0;
    const poll = async () => {
      await state.reload({ background: true });
      attempts += 1;
      timer.current = window.setTimeout(poll, Math.min(2000 * attempts, 10000));
    };
    timer.current = window.setTimeout(poll, 2000);
    return () => window.clearTimeout(timer.current);
  }, [state.data?.task.status, state.reload]);
  return state;
}

import type { ReactNode } from "react";

import type { ApiError } from "../api";

export const STATUS_LABELS = new Set([
  "RUNNING",
  "WAITING_APPROVAL",
  "WAITING_BATCH",
  "READY_TO_SETTLE",
  "APPROVED",
  "REJECTED",
  "FAILED",
  "SUCCEEDED",
  "SUCCEEDED_NO_ACTION",
]);

export function StatusPill({ status }: { status: string }) {
  const kind = status.toLowerCase().replaceAll("_", "-");
  return <span className={`status status-${kind}`}>{status}</span>;
}

export function StateView({
  loading,
  error,
  children,
}: {
  loading: boolean;
  error: ApiError | null;
  children: ReactNode;
}) {
  if (loading) return <div className="panel muted">Loading verified backend data…</div>;
  if (error) {
    return (
      <div className="panel disconnected" role="alert">
        <strong>Disconnected</strong>
        <span>{error.code}: {error.message}</span>
      </div>
    );
  }
  return <>{children}</>;
}

export function Metric({ label, value, accent = "cyan" }: { label: string; value: string; accent?: string }) {
  return <div className={`metric accent-${accent}`}><span>{label}</span><strong>{value}</strong></div>;
}

export function SectionTitle({ title, note }: { title: string; note: string }) {
  return <div className="section-title"><h2>{title}</h2><span>{note}</span></div>;
}

export function KeyValue({ label, value, title }: { label: string; value: ReactNode; title?: string }) {
  return <div className="key-value"><span>{label}</span><strong title={title}>{value}</strong></div>;
}

const MAX_DETERMINISTIC_SEED = "2147483647";

export type SeedValidation =
  | { valid: true; value: number; error: null }
  | { valid: false; value: null; error: string };

export function validateDeterministicSeed(rawValue: string): SeedValidation {
  if (rawValue === "") {
    return { valid: false, value: null, error: "Enter a deterministic seed." };
  }
  if (!/^\d+$/.test(rawValue)) {
    return {
      valid: false,
      value: null,
      error: "Seed must be a whole number from 0 to 2147483647.",
    };
  }
  const normalised = rawValue.replace(/^0+(?=\d)/, "");
  if (
    normalised.length > MAX_DETERMINISTIC_SEED.length
    || (
      normalised.length === MAX_DETERMINISTIC_SEED.length
      && normalised > MAX_DETERMINISTIC_SEED
    )
  ) {
    return {
      valid: false,
      value: null,
      error: "Seed must not exceed 2147483647.",
    };
  }
  return { valid: true, value: Number(normalised), error: null };
}

export function orderedEvents<T extends { sequence: number }>(events: T[]): T[] {
  return [...events].sort((a, b) => a.sequence - b.sequence);
}

export function approvalTiming(expiresAt: string | undefined, nowMs = Date.now()) {
  if (!expiresAt) return { expired: true, remaining: "00:00" };
  const remainingMs = new Date(expiresAt).getTime() - nowMs;
  if (!Number.isFinite(remainingMs) || remainingMs <= 0) {
    return { expired: true, remaining: "00:00" };
  }
  const remainingSeconds = Math.ceil(remainingMs / 1000);
  const minutes = Math.floor(remainingSeconds / 60);
  const seconds = remainingSeconds % 60;
  return {
    expired: false,
    remaining: `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`,
  };
}

function normaliseOffset(value: string): string {
  if (value === "GMT" || value === "UTC") return "+00:00";
  const match = value.match(/^(?:GMT|UTC)([+-])(\d{1,2})(?::(\d{2}))?$/);
  if (!match) return value;
  return `${match[1]}${match[2].padStart(2, "0")}:${match[3] || "00"}`;
}

export function formatExpiry(expiresAt: string, timeZone?: string): string {
  const zone = timeZone || "Asia/Singapore";
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: zone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
    timeZoneName: "shortOffset",
  }).formatToParts(new Date(expiresAt));
  const part = (type: Intl.DateTimeFormatPartTypes) => (
    parts.find((item) => item.type === type)?.value || ""
  );
  return `${part("year")}-${part("month")}-${part("day")} ${part("hour")}:${part("minute")}:${part("second")} ${normaliseOffset(part("timeZoneName"))}`;
}

export function formatQuantity(value: unknown, symbol: string) {
  const exact = String(value);
  const numeric = Number(value);
  const display = Number.isFinite(numeric)
    ? new Intl.NumberFormat("en-US", {
        useGrouping: false,
        maximumFractionDigits: 8,
      }).format(numeric)
    : exact;
  return {
    display,
    exact,
    unit: symbol.split("/")[0] || symbol,
  };
}

export function formatRatioAsPercent(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value !== "string" && typeof value !== "number") return "—";
  const source = typeof value === "string" ? value.trim() : String(value);
  if (!/^(?:0|[1-9]\d*)(?:\.\d+)?$/.test(source)) return "—";
  const numeric = Number(source);
  if (!Number.isFinite(numeric) || numeric < 0 || numeric > 1) return "—";
  return `${(numeric * 100).toFixed(1)}%`;
}

const FORBIDDEN_DISPLAY_KEYS = new Set([
  "chain_of_thought",
  "reasoning",
  "witness",
  "witness_plaintext",
  "proof",
  "proof_body",
  "api_key",
  "operator_token",
  "private_key",
  "mnemonic",
]);

export function sanitiseForDisplay(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sanitiseForDisplay);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([key]) => !FORBIDDEN_DISPLAY_KEYS.has(key.toLowerCase()))
        .map(([key, item]) => [key, sanitiseForDisplay(item)]),
    );
  }
  return value;
}

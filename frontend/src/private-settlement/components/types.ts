import type { PrivateSettlementIntent } from "../api";

export type DraftIntent = {
  intent: PrivateSettlementIntent;
  signature: string;
  proofHex: string;
  side: "BUY" | "SELL";
};

export type WalletAmounts = {
  base: bigint;
  quote: bigint;
  baseAllowance: bigint;
  quoteAllowance: bigint;
};

export type SideCounts = { buys: number; sells: number };

export function shortValue(value: string): string {
  return value.length > 18 ? `${value.slice(0, 8)}…${value.slice(-6)}` : value;
}

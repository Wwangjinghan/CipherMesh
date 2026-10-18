const API_BASE = import.meta.env.VITE_PRIVATE_SETTLEMENT_API_URL || "";

export type PrivateSettlementConfig = {
  chainId: number;
  settlementContract: string;
  baseToken: string;
  quoteToken: string;
  baseDecimals: number;
  quoteDecimals: number;
  pairId: string;
  intentPolicyHash: string;
  verifierEpoch: number;
  unsafeEzklOptIn: boolean;
  environment: "research-testnet";
  proofVerification: "offchain-ezkl";
  artifactCheckMode: "UNSAFE" | "UNSAFE_DISABLED";
  contractVerifiesEzkl: false;
  verifierTrustModel: "trusted-service";
  chainTimestamp: number;
  intentTtlSeconds: number;
  batchTtlSeconds: number;
  permitGraceSeconds: number;
};

export type TypedData = {
  domain: Record<string, string | number>;
  primaryType: string;
  types: Record<string, Array<{ name: string; type: string }>>;
  message: Record<string, string | number>;
};

export type PrivateSettlementIntent = {
  intentId: string;
  owner: string;
  pairId: string;
  baseToken: string;
  quoteToken: string;
  side: number;
  quantityBaseAtoms: string;
  limitPriceQuoteAtomsPerBaseAtom: string;
  maxPayAtoms: string;
  minReceiveAtoms: string;
  nonce: string;
  deadline: string;
  policyHash: string;
};

export type UserAllocationPackage = {
  batchId: string;
  batchHash: string;
  owner: string;
  status: string;
  signature: string | null;
  allocation: Record<string, string | number>;
  privateAllocation: {
    intentId: string;
    side: "BUY" | "SELL";
    originalQuantityBaseAtoms: string;
    filledQuantityBaseAtoms: string;
    unfilledQuantityBaseAtoms: string;
    limitPriceQuoteAtomsPerBaseAtom: string;
    clearingPriceQuoteAtomsPerBaseAtom: string;
    maxPayAtoms: string;
    minReceiveAtoms: string;
    fills: Array<{ quantityBaseAtoms: string; priceQuoteAtomsPerBaseAtom: string; quoteAmountAtoms: string }>;
  };
  allocationTypedData: TypedData;
  declineTypedData: TypedData;
};

export type BatchStatus = {
  batchId: string;
  batchHash: string;
  status: string;
  errorCode: string | null;
  batchDeadline: number;
  permitDeadline: number;
  signedCount: number;
  requiredSignatureCount: number;
  txHash: string | null;
  receiptStatus: number | null;
  blockNumber: number | null;
  events: Array<{ event: string; args: Record<string, string | number>; txHash: string; logIndex: number; blockNumber: number }>;
  historySource: string;
};

async function call<T>(path: string, init?: RequestInit, timeout = 20_000): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const code = typeof body.errorCode === "string" ? body.errorCode : "BACKEND_ERROR";
      throw new Error(`${code}${body.stage ? ` (${body.stage})` : ""}`);
    }
    return body as T;
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") throw new Error("Backend request timed out; query the request or batch status before retrying.", { cause: error });
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

export const privateSettlementApi = {
  config: () => call<PrivateSettlementConfig>("/api/private-settlements/config"),
  intentTypedData: (request: Record<string, string>) =>
    call<{ intent: PrivateSettlementIntent; typedData: TypedData }>("/api/private-settlements/intents/typed-data", { method: "POST", body: JSON.stringify(request) }),
  prepare: (idempotencyKey: string, intents: Array<{ intent: PrivateSettlementIntent; signature: string; proofHex: string }>) =>
    call<{ batch: { batchId: string }; batchHash: string; status: string; fills: unknown[] }>(
      "/api/private-settlements/batches/prepare", { method: "POST", body: JSON.stringify({ idempotencyKey, intents }) }, 240_000),
  requestStatus: (key: string) => call<{ status: string; errorCode: string | null }>(`/api/private-settlements/requests/${encodeURIComponent(key)}`),
  status: (batchId: string) => call<BatchStatus>(`/api/private-settlements/batches/${encodeURIComponent(batchId)}`),
  allocation: (batchId: string, owner: string) => call<UserAllocationPackage>(
    `/api/private-settlements/batches/${encodeURIComponent(batchId)}/allocations/${encodeURIComponent(owner)}`),
  submitAllocationSignature: (batchId: string, owner: string, signature: string) => call<BatchStatus>(
    `/api/private-settlements/batches/${encodeURIComponent(batchId)}/allocations/${encodeURIComponent(owner)}/signature`,
    { method: "POST", body: JSON.stringify({ signature }) }),
  decline: (batchId: string, owner: string, deadline: string | number, signature: string) => call<BatchStatus>(
    `/api/private-settlements/batches/${encodeURIComponent(batchId)}/allocations/${encodeURIComponent(owner)}/decline`,
    { method: "POST", body: JSON.stringify({ deadline, signature }) }),
  recordWalletTransaction: (batchId: string, owner: string, txHash: string) => call<BatchStatus>(
    `/api/private-settlements/batches/${encodeURIComponent(batchId)}/transactions/${encodeURIComponent(owner)}`,
    { method: "POST", body: JSON.stringify({ txHash }) }),
  calldata: (batchId: string) => call<{ chainId: number; to: string; value: string; data: string; batchHash: string }>(
    `/api/private-settlements/batches/${encodeURIComponent(batchId)}/calldata`),
  sync: () => call<{ latestBlock: number; indexedThrough: number; logsSeen: number }>("/api/private-settlements/indexer/sync", { method: "POST", body: "{}" }, 60_000),
  history: (owner: string) => call<{ source: string; events: Array<Record<string, unknown>> }>(`/api/private-settlements/history/${encodeURIComponent(owner)}`),
};

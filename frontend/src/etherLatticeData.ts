export type LatticeStageStatus = "COMPLETE" | "ACTIVE" | "PENDING";
export type ConstraintStatus = "PASS" | "PENDING" | "BLOCKED";

export type ConstraintPresentation = {
  id: "authorization" | "funding" | "freshness" | "compliance" | "settlement";
  label: string;
  status: ConstraintStatus;
  detail: string;
};

export type LifecycleStagePresentation = {
  id: "sign" | "propose" | "commit" | "validate" | "allocate" | "settle";
  sequence: number;
  label: string;
  status: LatticeStageStatus;
  summary: string;
  reason: string;
  timestamp: string;
  constraintIds: ConstraintPresentation["id"][];
  evidenceRefs: string[];
};

export type IntentPresentation = {
  intentId: string;
  principal: string;
  assetPair: string;
  targetAmount: string;
  executionPolicy: string;
  validUntil: string;
  currentStage: LifecycleStagePresentation["id"];
  constraintStatus: string;
};

export interface EtherLatticeViewModel {
  intent: IntentPresentation;
  stages: LifecycleStagePresentation[];
  constraints: ConstraintPresentation[];
  evidence: Array<{ label: string; value: string; status: string }>;
  signedPolicy: {
    policyId: string;
    signer: string;
    digest: string;
    authorization: string;
  };
  telemetry: {
    networkHealth: { label: string; value: string; qualifier: string };
    proofEfficiency: { value: string; block: string; trend: number[] };
    integrity: Array<{ label: string; value: string }>;
    load: number[];
    feed: Array<{ time: string; event: string; status: "PASS" | "PENDING" | "ROUTED"; stage: string }>;
    footer: Array<{ label: string; value: string }>;
  };
  source: "mock" | "readonly";
  generatedAt: string;
}

export const etherLatticeMockData: EtherLatticeViewModel = {
  source: "mock",
  generatedAt: "2026-08-20T06:30:00+08:00",
  intent: {
    intentId: "INT-ETHER-017",
    principal: "agent-b-principal",
    assetPair: "BTC / USDT",
    targetAmount: "20 BTC residual BUY",
    executionPolicy: "Max 40 bps · PARTIAL_OK",
    validUntil: "2026-08-20 06:45:00 +08:00",
    currentStage: "validate",
    constraintStatus: "4 PASS · 1 PENDING",
  },
  constraints: [
    { id: "authorization", label: "Authorization", status: "PASS", detail: "Resource-bound signer and nonce are verified." },
    { id: "funding", label: "Funding", status: "PASS", detail: "Simulation balance covers the bounded target amount." },
    { id: "freshness", label: "Freshness", status: "PASS", detail: "Intent, policy, and price fixtures remain inside their validity windows." },
    { id: "compliance", label: "Compliance", status: "PASS", detail: "Deterministic policy rules permit this simulated action." },
    { id: "settlement", label: "Settlement Feasibility", status: "PENDING", detail: "Allocation must finish before a mock settlement receipt can be issued." },
  ],
  stages: [
    {
      id: "sign", sequence: 1, label: "Sign", status: "COMPLETE",
      summary: "The principal authorizes an exact, resource-bound intent.",
      reason: "EIP-712 simulation signature verified; no browser key custody.",
      timestamp: "2026-08-20 06:30:01 +08:00",
      constraintIds: ["authorization"], evidenceRefs: ["SIG-017", "NONCE-204"],
    },
    {
      id: "propose", sequence: 2, label: "Propose", status: "COMPLETE",
      summary: "A structured execution proposal carries bounded trade terms.",
      reason: "Proposal schema and funding envelope are valid.",
      timestamp: "2026-08-20 06:30:02 +08:00",
      constraintIds: ["funding", "freshness"], evidenceRefs: ["PROP-017"],
    },
    {
      id: "commit", sequence: 3, label: "Commit", status: "COMPLETE",
      summary: "Terms are bound to a deterministic application-layer commitment.",
      reason: "Commitment matches the signed policy digest. This is not Policy ZK.",
      timestamp: "2026-08-20 06:30:03 +08:00",
      constraintIds: ["authorization", "compliance"], evidenceRefs: ["COMMIT-8A71"],
    },
    {
      id: "validate", sequence: 4, label: "Validate", status: "ACTIVE",
      summary: "Independent hard gates are evaluated before allocation.",
      reason: "Authorization, funding, freshness, and compliance pass; settlement feasibility remains pending.",
      timestamp: "2026-08-20 06:30:04 +08:00",
      constraintIds: ["authorization", "funding", "freshness", "compliance", "settlement"],
      evidenceRefs: ["POLICY-017", "VALIDATION-5F2C"],
    },
    {
      id: "allocate", sequence: 5, label: "Allocate", status: "PENDING",
      summary: "Eligible intent volume is allocated under explicit fill rules.",
      reason: "Waiting for deterministic validation to complete; no allocation has executed.",
      timestamp: "Pending",
      constraintIds: ["settlement"], evidenceRefs: [],
    },
    {
      id: "settle", sequence: 6, label: "Settle", status: "PENDING",
      summary: "Only validated residual exposure may reach the Mock Router.",
      reason: "No settlement attempted. No real funds and no external router call.",
      timestamp: "Pending",
      constraintIds: ["settlement"], evidenceRefs: [],
    },
  ],
  signedPolicy: {
    policyId: "POLICY-DEMO-017",
    signer: "0x71C4…9A2E",
    digest: "0x8a71…f2c0",
    authorization: "BUY ≤ 20 BTC · max slippage 40 bps · PARTIAL_OK",
  },
  telemetry: {
    networkHealth: { label: "CRYSTAL CLEAR", value: "99.8%", qualifier: "DEMO HEALTH MODEL" },
    proofEfficiency: { value: "99.8%", block: "SIMULATED VERIFIED BLOCK: 18,734,872", trend: [38, 42, 41, 48, 47, 54, 57, 61, 66, 64, 72, 76] },
    integrity: [
      { label: "Structural Stability", value: "99.7%" },
      { label: "Node Consensus", value: "99.3%" },
      { label: "Encryption Coverage", value: "99.9%" },
      { label: "Shard Dispersion", value: "99.1%" },
      { label: "Cross-Chain Sync", value: "97.6%" },
    ],
    load: [31, 48, 39, 66, 51, 72, 58, 82, 63, 76, 55, 68],
    feed: [
      { time: "14:37:28", event: "Treasury rebalance intent committed", status: "PASS", stage: "COMMIT" },
      { time: "14:37:26", event: "Settlement constraints verified", status: "PASS", stage: "VALIDATE" },
      { time: "14:37:23", event: "CoW batch allocation prepared", status: "ROUTED", stage: "ALLOCATE" },
      { time: "14:37:19", event: "Agent budget bounded for propagation", status: "PASS", stage: "PROPOSE" },
      { time: "14:37:16", event: "Settlement evidence receipt pending", status: "PENDING", stage: "SETTLE" },
    ],
    footer: [
      { label: "NODES ONLINE", value: "24 / 24 DEMO" },
      { label: "TOTAL INTENTS", value: "1 SIMULATED" },
      { label: "ZK-PROOFS VERIFIED", value: "FIXTURE ONLY" },
      { label: "AVG. LATENCY", value: "42ms MODEL" },
      { label: "NETWORK THROUGHPUT", value: "DEMO TELEMETRY" },
    ],
  },
  evidence: [
    { label: "Signature", value: "SIG-017", status: "VERIFIED" },
    { label: "Commitment", value: "COMMIT-8A71", status: "BOUND" },
    { label: "Policy validation", value: "VALIDATION-5F2C", status: "PASS" },
    { label: "Execution receipt", value: "Not issued", status: "PENDING" },
  ],
};

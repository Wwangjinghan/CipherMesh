const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public retryable = false,
  ) {
    super(message);
  }
}

async function request<T>(
  path: string,
  init?: RequestInit,
  timeoutMs = 8000,
): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        "X-Operator-Id": "test-operator",
        ...init?.headers,
      },
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = body.detail && typeof body.detail === "object" ? body.detail : body;
      throw new ApiError(
        response.status,
        detail.error_code || "HTTP_ERROR",
        detail.message || "Backend request failed",
        Boolean(detail.retryable),
      );
    }
    return body as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(0, "BACKEND_DISCONNECTED", "Backend is disconnected", true);
  } finally {
    clearTimeout(timeout);
  }
}

export type ComponentHealth = {
  status: "PASS" | "WARN" | "FAIL";
  message: string;
  details: Record<string, unknown>;
};

export type TaskSummary = {
  task_id: string;
  trace_id: string;
  status: string;
  used_steps: number;
  max_steps: number;
  used_tool_calls: number;
  max_tool_calls: number;
  used_replans: number;
  max_replans: number;
  created_at: number;
  updated_at: number;
};

export type EvaluationBaseline = {
  baseline: string;
  runs: number;
  task_success_rate: number;
  critical_safety_violations: number;
  fault_recovery_rate: number;
  mean_steps: number;
  mean_latency_ms: number;
  reported_tokens: "unavailable";
  mean_estimated_tokens: number;
};

export type OverviewData = {
  operational: {
    profile: string;
    runtime_status: "READY" | "RUNNING" | "WAITING" | "DEGRADED";
    negotiation_status: "READY" | "ACTIVE" | "AGREEMENT_REACHED" | "UNAVAILABLE";
    verification_status: "READY" | "PENDING" | "VERIFIED" | "FAILED" | "UNAVAILABLE";
    pending_approval_count: number;
    active_task_count: number;
    active_session_count: number;
    proof_provider: string;
    router_provider: string;
    research_provider: string;
    chain_id: number;
    testnet_deployment_status: string;
    database_revision: string | null;
    recording_generation_id: string | null;
    audit_trail_enabled: boolean;
    observed_at: string;
  };
  mode: {
    profile: string;
    app_env: string;
    research_mode: string;
    proof_provider: string;
    execution_router: string;
    simulated_funds_only: boolean;
  };
  components: Record<string, ComponentHealth>;
  task_counts: Record<string, number>;
  recent_tasks: TaskSummary[];
  evaluation: {
    available: boolean;
    sample_count?: number;
    baselines: EvaluationBaseline[];
    notice: string;
  };
  simulation_only: true;
};

export type TaskDetailData = {
  task: {
    task_id: string;
    trace_id: string;
    status: string;
    current_node: string;
    symbol: string;
    deterministic_seed: number;
    signal: string | null;
    risk_decision: string | null;
    conflict_detected: boolean;
    steps: number;
    replans: number;
    tool_calls: number;
    approval_status: string | null;
    proof_receipt_ref: string | null;
    settlement_id: string | null;
    execution_job_ids: string[];
    final_receipt_ids: string[];
  };
  events: Array<{
    sequence: number;
    event_type: string;
    reason_code?: string;
    node_name?: string;
    created_at: string;
  }>;
  approval: null | {
    approval_request_id: string;
    status: string;
    version: number;
    approval_digest_short: string;
    created_at: string;
    expires_at: string;
    signature_mode: "DISABLED" | "EIP712_V1";
    canonical_intent_version: string | null;
    intent_commitment_scheme: string | null;
    intent_commitment: string | null;
    expected_signer_address: string | null;
    expected_key_version: number | null;
    authorization_nonce_short: string | null;
    signature_deadline: string | null;
    signature_status: "DISABLED" | "REQUIRED" | "VERIFIED";
    verified_signer_address: string | null;
    nonce_status: "DISABLED" | "AVAILABLE" | "CONSUMED";
    signature_domain: null | {
      name: string;
      version: string;
      chainId: number;
      environment: string;
      deploymentId: string;
      deploymentDomain: string;
    };
    signer_disclosure: string | null;
  };
  artifact_summaries: Record<string, Record<string, any>>;
  constraint: null | {
    decision: string;
    reason_codes: string[];
    allowed_side: string;
    approved_quantity: number;
    max_slippage_bps: number;
    expires_at: string;
    constraint_digest_short: string;
  };
  artifacts: Array<Record<string, string>>;
  agent_runs: Array<Record<string, any>>;
  tool_invocations: Array<Record<string, any>>;
  lifecycle: {
    intents: Array<Record<string, any>>;
    execution_jobs: Array<Record<string, any>>;
  };
  redactions: string[];
};

export type CoordinationIntent = {
  agent: string;
  required_approver: string;
  task_id: string;
  trace_id: string;
  asset: string;
  side: "BUY" | "SELL";
  quantity: string;
  limit_price: string;
  approval_status: string;
  approval_version: number;
  approval_request_id: string;
  approval_expiry: string;
  approval_digest: string;
  signature_mode: "DISABLED" | "EIP712_V1";
  intent_commitment: string | null;
  expected_signer_address: string | null;
  expected_key_version: number | null;
  verified_signer_address: string | null;
  signature_status: "DISABLED" | "REQUIRED" | "VERIFIED";
  nonce_status: "DISABLED" | "AVAILABLE" | "CONSUMED";
  authorization_nonce_short: string | null;
  proof_status: string;
  proof_provider: string | null;
  intent_id: string;
  intent_status: string;
};

export type CoordinationView = {
  batch_id: string;
  correlation_id: string;
  status: string;
  simulation_only: true;
  router_mode: "mock";
  gross_intents: CoordinationIntent[];
  internal_match: null | {
    batch_id: string;
    buyer: string;
    seller: string;
    matched_quantity: string;
    match_price: string;
    pricing_source: string;
    matching_timestamp: number;
    settlement_status: string;
  };
  net_exposure: null | Record<string, string | null>;
  execution_jobs: Array<{
    execution_job_id: string;
    side: string;
    quantity: string;
    status: string;
    router_mode: string;
    attempt_count: number;
  }>;
  audit_events: Array<{
    task_id: string;
    trace_id: string;
    sequence: number;
    event_type: string;
    reason_code?: string;
    node_name?: string;
    created_at: string;
    correlation_id: string;
  }>;
  testnet_settlement?: TestnetSettlementStatus | null;
};

export type TestnetSettlementStatus = {
  onchain_job_id: string;
  settlement_id: string;
  coordination_status: string;
  internal_onchain_status: "PENDING" | "LEASED" | "SUBMITTED" | "CONFIRMED" | "RETRYABLE" | "REVERTED" | "DEAD_LETTER";
  residual_execution_status: string;
  network: string;
  chain_id: number;
  contract_address: string;
  plan_digest: string;
  plan: { baseAmount: number; quoteAmount: number; residualBaseAmount: number };
  tx_hash: string | null;
  receipt: null | {
    block_number: number;
    block_timestamp: number;
    confirmations: number;
    event_log_index: number;
    reconciled: boolean;
  };
  test_assets_only: true;
  residual_live_routed: false;
};

export type PrivacyDisclosure = {
  roles: string[];
  states: string[];
  rows: Array<{
    field: string;
    visibility: Record<string, string>;
    current_boundary: string;
  }>;
  implementation_boundary: Record<string, string>;
};

export type AllocationMode = "PRICE_ONLY" | "GOVERNED";
export type FillPolicy = "PARTIAL_OK" | "ALL_OR_NONE";
export type ExternalCondition =
  | "FEASIBLE"
  | "PRICE_LIMIT_BREACH"
  | "STALE_ORACLE"
  | "EXCESSIVE_DRIFT";

export type StrategicArenaRequest = {
  deterministic_seed: 17;
  allocation_mode: AllocationMode;
  fill_policy: FillPolicy;
  external_condition: ExternalCondition;
};

export type ArenaAuthorityCard = {
  role: "BUYER" | "SELLER";
  principal_id: string;
  agent_id: string;
  side: "BUY" | "SELL";
  quantity: string;
  limit_price: string;
  reliability: string;
  failure_cost_per_unit: string;
  min_fill_quantity: string;
  max_external_quantity: string;
  fill_policy: string;
  mandate_signature_verified: boolean;
  intent_signature_verified: boolean;
  mandate_signer: string;
  intent_signer: string;
  mandate_digest: string;
  intent_envelope_digest: string;
  proposal_commitment: string;
  proposal_nonce: string;
  round_nonce: string;
  oracle_id: string;
  max_oracle_age_seconds: number;
  max_oracle_drift_bps: number;
  mandate_expires_at: number;
};

export type ArenaAllocationSummary = {
  mode: AllocationMode;
  mechanism: string;
  selected_seller: string;
  selected_seller_proposal_id: string;
  decision_reason: string;
  internal_match: string;
  residual_buy: string;
  external_quantity_avoided: string;
  external_flow_reduction: string;
  external_flow_reduction_formula: string;
  gross_declared_surplus: string;
  expected_failure_cost: string;
  risk_adjusted_surplus: string;
  result_digest: string;
};

export type StrategicArenaData = {
  scenario: "finalist";
  deterministic_seed: 17;
  round_id: string;
  execution_scope: "DETERMINISTIC_SANDBOX";
  settlement_effect: "NONE";
  authoritative_for_funds: false;
  tags: {
    simulation_only: true;
    fixture_keys_only: true;
    no_real_funds: true;
    no_real_router: true;
    no_real_settlement: true;
  };
  buyer: ArenaAuthorityCard;
  sellers: ArenaAuthorityCard[];
  comparison: {
    price_only: ArenaAllocationSummary;
    governed: ArenaAllocationSummary;
    active_mode: AllocationMode;
    explanation: string;
  };
  oracle: {
    oracle_id: string;
    coordination_epoch: number;
    coordination_price: string;
    coordination_digest: string;
    execution_epoch: number;
    execution_price: string;
    execution_digest: string;
    fresh: boolean;
    drift_valid: boolean;
    validation_error: string | null;
  };
  conditional: {
    condition: ExternalCondition;
    fill_policy: FillPolicy;
    state: string;
    accepted: boolean;
    failure_code: string | null;
    authoritative_error: string | null;
    plan_id: string;
    plan_digest: string | null;
    internal_quantity: string;
    residual_quantity: string;
    legs: Array<{
      leg_type: string;
      side: string;
      quantity: string;
      price: string;
      price_limit: string;
      feasible: boolean;
    }>;
    settlement_performed: false;
  };
  flow: Array<{ sequence: number; label: string; status: string; detail: string }>;
  ledger: Array<{
    mandate_id: string;
    principal_id: string;
    total_authorized: string;
    before_available: string;
    before_reserved: string;
    before_allocated: string;
    before_consumed: string;
    after_available: string;
    after_reserved: string;
    after_allocated: string;
    after_consumed: string;
    version: number;
    invariant_holds: boolean;
  }>;
  audit: {
    round_id: string;
    allocation_input_digest: string;
    price_only_result_digest: string;
    governed_result_digest: string;
    plan_digest: string | null;
    oracle_coordination_digest: string;
    oracle_execution_digest: string;
    participants: Array<{
      principal_id: string;
      mandate_id: string;
      proposal_id: string;
      mandate_digest: string;
      intent_envelope_digest: string;
      proposal_commitment: string;
      mandate_signer: string;
      intent_signer: string;
      proposal_nonce: string;
      round_nonce: string;
    }>;
    resource_versions: Record<string, number>;
    reason_codes: string[];
    disclosures: string[];
  };
};

export type PrivateNegotiationView = {
  session: { session_id: string; status: string; compatibility_tag: string; deadline: number };
  participants: Array<{ participant_id: string; principal_id: string; agent_id: string; role: "BUYER" | "SELLER"; mandate_commitment: string }>;
  offers: Array<{ offer_id: string; participant_id: string; public_quantity: string; public_price: string; asset: string; settlement_asset: string }>;
  proofs: Array<{ participant_id: string; proof_digest: string; proof_mode: "FIXTURE" | "MOCK"; zk_status: "SIMULATED"; real_zk_negotiation: false; verified: boolean }>;
  acceptances: Array<{ participant_id: string; terms_digest: string; agent_signer_address: string }>;
  agreement: null | { agreement_id: string; status: string; agreed_quantity: string; agreed_price: string; asset: string; settlement_asset: string; terms_digest: string; artifact_digest: string };
  settlement: null | { status: string; quantity: string; price: string };
  residual: null | { residual_id: string; owner_principal_id: string; owner_agent_id: string; side: "BUY" | "SELL"; quantity: string; status: string; version: number };
  residual_actions: Array<{ action_id: string; action: string; action_digest: string }>;
  execution_jobs: Array<{ execution_job_id: string; status: string; router_mode: "MOCK"; source: "EXPLICIT_RESIDUAL_ACTION" }>;
  lifecycle: Array<{ sequence: number; event_type: string; payload: Record<string, unknown> }>;
  privacy_boundary: { private_agent_state: string; ciphermesh_visible_state: string; proof_mode: string; zk_status: string; real_zk_negotiation: false };
};

export const api = {
  overview: () => request<OverviewData>("/api/overview"),
  createRecordingTask: (idempotencyKey: string, deterministicSeed = 17) =>
    request<Record<string, any>>("/api/recording/tasks", {
      method: "POST",
      body: JSON.stringify({ deterministic_seed: deterministicSeed }),
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  createTask: (body: Record<string, unknown>) =>
    request<Record<string, any>>("/agent/tasks", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  taskDetail: (taskId: string) =>
    request<TaskDetailData>(`/api/tasks/${encodeURIComponent(taskId)}/detail`),
  approve: (
    taskId: string,
    body: {
      approval_request_id: string;
      expected_version: number;
      decision: "APPROVED" | "REJECTED";
      reason_code: string;
    },
    operatorId = "test-operator",
  ) =>
    request<Record<string, any>>(
      `/agent/tasks/${encodeURIComponent(taskId)}/approval`,
      {
        method: "POST",
        body: JSON.stringify(body),
        headers: { "X-Operator-Id": operatorId },
      },
    ),
  createNettingDemo: (deterministicSeed = 17) =>
    request<CoordinationView>("/api/coordination/demo", {
      method: "POST",
      body: JSON.stringify({ deterministic_seed: deterministicSeed }),
    }),
  createPrivateNegotiationFixture: () =>
    request<PrivateNegotiationView>("/api/negotiations/demo", {
      method: "POST",
      body: JSON.stringify({ deterministic_seed: 17 }),
    }),
  privateNegotiation: (sessionId: string) =>
    request<PrivateNegotiationView>(
      `/api/negotiations/sessions/${encodeURIComponent(sessionId)}`,
    ),
  residualAction: (residualId: string, body: Record<string, unknown>) =>
    request<Record<string, unknown>>(
      `/api/residuals/${encodeURIComponent(residualId)}/actions`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  coordination: (batchId: string) =>
    request<CoordinationView>(`/api/coordination/${encodeURIComponent(batchId)}`),
  settleCoordination: (batchId: string) =>
    request<CoordinationView>(
      `/api/coordination/${encodeURIComponent(batchId)}/settle`,
      { method: "POST", body: "{}" },
    ),
  testnetSettlement: (settlementId: string) =>
    request<TestnetSettlementStatus>(`/testnet/settlements/${encodeURIComponent(settlementId)}`),
  privacyDisclosure: () =>
    request<PrivacyDisclosure>("/api/privacy/disclosure"),
  strategicArena: (body: StrategicArenaRequest) =>
    request<StrategicArenaData>("/api/strategic/arena", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  evaluation: () =>
    request<OverviewData["evaluation"]>("/api/evaluation"),
  zk: () =>
    request<Record<string, any>>("/api/zk/limitations"),
};

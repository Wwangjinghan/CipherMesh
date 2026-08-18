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
      throw new ApiError(
        response.status,
        body.error_code || "HTTP_ERROR",
        body.message || "Backend request failed",
        Boolean(body.retryable),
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

export const api = {
  overview: () => request<OverviewData>("/api/overview"),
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
  coordination: (batchId: string) =>
    request<CoordinationView>(`/api/coordination/${encodeURIComponent(batchId)}`),
  settleCoordination: (batchId: string) =>
    request<CoordinationView>(
      `/api/coordination/${encodeURIComponent(batchId)}/settle`,
      { method: "POST", body: "{}" },
    ),
  privacyDisclosure: () =>
    request<PrivacyDisclosure>("/api/privacy/disclosure"),
  evaluation: () =>
    request<OverviewData["evaluation"]>("/api/evaluation"),
  zk: () =>
    request<Record<string, any>>("/api/zk/limitations"),
};

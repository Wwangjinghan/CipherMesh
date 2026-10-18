import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  App,
  approvalTiming,
  formatExpiry,
  formatQuantity,
  formatRatioAsPercent,
  orderedEvents,
  routeFromPath,
  sanitiseForDisplay,
  validateDeterministicSeed,
} from "./App";
import faviconUrl from "./assets/favicon.svg";
import indexHtml from "../index.html?raw";
import appEntrySource from "./App.tsx?raw";
import appShellSource from "./app/AppShell.tsx?raw";
import operatorPagesSource from "./pages/OperatorPages.tsx?raw";

const overview = {
  operational: {
    profile: "demo-recording",
    runtime_status: "READY",
    negotiation_status: "READY",
    verification_status: "READY",
    pending_approval_count: 0,
    active_task_count: 0,
    active_session_count: 0,
    proof_provider: "fixture",
    router_provider: "mock",
    research_provider: "offline",
    chain_id: 11155111,
    testnet_deployment_status: "NOT_DEPLOYED",
    database_revision: "0006_recording_mode",
    recording_generation_id: "generation-123",
    audit_trail_enabled: true,
    observed_at: "2026-08-23T12:00:00+08:00",
  },
  mode: { profile: "demo-offline", app_env: "development", research_mode: "offline", proof_provider: "fixture", execution_router: "mock", simulated_funds_only: true },
  components: { database: { status: "PASS", message: "schema available", details: {} } },
  task_counts: { WAITING_APPROVAL: 1 },
  recent_tasks: [],
  evaluation: { available: true, sample_count: 3, baselines: [], notice: "simulation" },
  simulation_only: true,
};

const privateSettlementConfig = {
  chainId: 31337,
  settlementContract: "0x2000000000000000000000000000000000000002",
  baseToken: "0x3000000000000000000000000000000000000003",
  quoteToken: "0x4000000000000000000000000000000000000004",
  baseDecimals: 8,
  quoteDecimals: 6,
  pairId: `0x${"11".repeat(32)}`,
  intentPolicyHash: `0x${"22".repeat(32)}`,
  verifierEpoch: 1,
  unsafeEzklOptIn: true,
  chainTimestamp: 2_000_000_000,
  intentTtlSeconds: 7200,
  batchTtlSeconds: 7200,
  permitGraceSeconds: 300,
  environment: "research-testnet",
  proofVerification: "offchain-ezkl",
  artifactCheckMode: "UNSAFE",
  contractVerifiesEzkl: false,
  verifierTrustModel: "trusted-service",
};

const detail = {
  task: {
    task_id: "task-123", trace_id: "trace-123", status: "WAITING_APPROVAL",
    current_node: "REQUEST_APPROVAL", symbol: "BTC/USDT", deterministic_seed: 17,
    signal: "BUY",
    risk_decision: "APPROVED", conflict_detected: false, steps: 7, replans: 0,
    tool_calls: 4, approval_status: "PENDING", proof_receipt_ref: null,
    settlement_id: null, execution_job_ids: [], final_receipt_ids: [],
  },
  events: [{ sequence: 2, event_type: "APPROVAL_REQUESTED", created_at: "2026-01-01T00:00:00Z" }],
  approval: {
    approval_request_id: "approval-1", status: "PENDING", version: 2,
    approval_digest_short: "abcd1234", created_at: "2026-01-01T00:00:00Z",
    expires_at: "2099-01-01T00:00:00Z",
  },
  artifact_summaries: {
    "quant.signal": { signal: "BUY", confidence: 0.82 },
    "risk.decision": { decision: "APPROVED", approved_quantity: 0.1 },
    "intent.proposed": { side: "BUY", quantity: 0.015903687713602732, symbol: "BTC/USDT", max_slippage_bps: 50 },
  },
  constraint: {
    decision: "APPROVED", reason_codes: ["WITHIN_CAP"], allowed_side: "BUY",
    approved_quantity: 0.1, max_slippage_bps: 50,
    expires_at: "2099-01-01T00:00:00Z", constraint_digest_short: "constraint12",
  },
  artifacts: [], agent_runs: [], tool_invocations: [],
  lifecycle: { intents: [], execution_jobs: [] },
  redactions: ["chain_of_thought", "witness_plaintext", "proof_body"],
};

const coordination = {
  batch_id: "batch-123456789",
  correlation_id: "batch-123456789",
  status: "READY_TO_SETTLE",
  simulation_only: true,
  router_mode: "mock",
  gross_intents: [
    {
      agent: "agent-a-principal", required_approver: "agent-a-approver",
      task_id: "task-a", trace_id: "trace-a", asset: "BTC/USDT", side: "BUY",
      quantity: "100", limit_price: "65000", approval_status: "PENDING",
      approval_version: 1, approval_request_id: "approval-a",
      approval_expiry: "2099-01-01T00:00:00Z", approval_digest: "digest-a",
      proof_status: "NOT_SUBMITTED", proof_provider: null, intent_id: "intent-a",
      intent_status: "NOT_SUBMITTED",
    },
    {
      agent: "agent-b-principal", required_approver: "agent-b-approver",
      task_id: "task-b", trace_id: "trace-b", asset: "BTC/USDT", side: "SELL",
      quantity: "80", limit_price: "65000", approval_status: "APPROVED",
      approval_version: 2, approval_request_id: "approval-b",
      approval_expiry: "2099-01-01T00:00:00Z", approval_digest: "digest-b",
      proof_status: "VALID", proof_provider: "fixture", intent_id: "intent-b",
      intent_status: "VERIFIED",
    },
  ],
  internal_match: {
    batch_id: "batch-123456789", buyer: "agent-a-principal", seller: "agent-b-principal",
    matched_quantity: "79", match_price: "65000",
    pricing_source: "single-price maximum-volume call auction",
    matching_timestamp: 1, settlement_status: "SETTLED",
  },
  net_exposure: {
    gross_buy: "100", gross_sell: "80", internal_matched_quantity: "79",
    residual_buy: "21", residual_sell: "1", net_exposure: "20",
    external_execution_quantity: "20", externally_avoided_quantity: "158",
    netting_reduction_ratio: "0.877777777777777777", clearing_price: "65000",
    net_side: "BUY", matching_rule: "single-price maximum-volume call auction",
  },
  execution_jobs: [{
    execution_job_id: "job-123456789", side: "BUY", quantity: "20",
    status: "COMPLETED", router_mode: "mock", attempt_count: 1,
  }],
  audit_events: [{
    task_id: "task-a", trace_id: "trace-a", sequence: 1,
    event_type: "BATCH_MATCHED", reason_code: "batch-123456789",
    created_at: "2026-08-11T00:00:00Z", correlation_id: "batch-123456789",
  }],
};

const privacyRoles = [
  "Originating Agent",
  "Counterparty Agent",
  "Matcher/Coordinator",
  "Human Approver",
  "Execution Adapter",
  "Auditor",
];

const privacyRow = (field: string, values: string[], currentBoundary: string) => ({
  field,
  visibility: Object.fromEntries(privacyRoles.map((role, index) => [role, values[index]])),
  current_boundary: currentBoundary,
});

const privacyDisclosure = {
  roles: privacyRoles,
  states: ["Private", "Committed", "Proven", "Selectively disclosed", "Visible after approval", "Visible after match", "Public to execution layer", "Audit-only", "Not currently protected"],
  rows: [
    privacyRow("Agent identity", Array(6).fill("Not currently protected"), "P0 operator APIs expose principal identifiers; full RBAC is not implemented."),
    privacyRow("Strategy rationale", ["Private", "Private", "Selectively disclosed", "Selectively disclosed", "Private", "Audit-only"], "Structured reason codes may be disclosed; Chain-of-Thought is rejected and never persisted."),
    privacyRow("Full portfolio position", Array(6).fill("Private"), "Not collected by the P0 demo."),
    privacyRow("Asset", ["Visible after approval", "Visible after match", "Visible after approval", "Visible after approval", "Public to execution layer", "Audit-only"], "Visible in approval, settlement, execution, and audit records."),
    privacyRow("Side", ["Visible after approval", "Visible after match", "Visible after approval", "Visible after approval", "Public to execution layer", "Audit-only"], "Bound by approval digest and proof receipt context."),
    privacyRow("Quantity", ["Visible after approval", "Visible after match", "Visible after approval", "Visible after approval", "Public to execution layer", "Audit-only"], "Exact quantity is disclosed in P0; it is not hidden by the current circuit."),
    privacyRow("Price constraint", ["Visible after approval", "Visible after match", "Visible after approval", "Visible after approval", "Public to execution layer", "Audit-only"], "Exact limit price is disclosed to matching and execution."),
    privacyRow("Risk limit", ["Private", "Private", "Committed", "Selectively disclosed", "Private", "Audit-only"], "Policy rules remain private; capsule digest and approved constraints are disclosed."),
    privacyRow("Approval decision", ["Visible after approval", "Visible after approval", "Visible after approval", "Visible after approval", "Audit-only", "Audit-only"], "Actor, version, digest, decision, and timestamps are durable audit data."),
    privacyRow("Proof receipt", ["Proven", "Proven", "Proven", "Committed", "Proven", "Audit-only"], "UI exposes receipt status/digest, not proof body. Fixture and real EZKL modes are distinct."),
    privacyRow("Match result", ["Visible after match", "Visible after match", "Visible after match", "Visible after match", "Public to execution layer", "Audit-only"], "P0 operator view exposes both counterparties; private matching is not implemented."),
    privacyRow("Net exposure", ["Visible after match", "Visible after match", "Visible after match", "Visible after match", "Public to execution layer", "Audit-only"], "Only residual exposure becomes an ExecutionJob."),
    privacyRow("Execution receipt", ["Visible after match", "Visible after match", "Visible after match", "Visible after match", "Public to execution layer", "Audit-only"], "Mock Router receipt only; no real-money or on-chain settlement claim."),
    privacyRow("Audit metadata", Array(6).fill("Audit-only"), "Task trace IDs and shared correlation ID join the lifecycle."),
  ],
  implementation_boundary: {
    matching_privacy: "not implemented; P0 matching is not private",
    poseidon_v2: "application-layer commitment; not circuit-bound",
    fixture_proof: "deterministic simulation receipt, not a real ZK proof",
    real_ezkl: "separate provider path; current circuit inputs and outputs are public",
    identity_enforcement: "resource-bound demo approvers are enforced; complete RBAC is not implemented",
  },
};

function response(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  }));
}

describe("CipherMesh console", () => {
  it("keeps the stable App entry as a composition boundary", () => {
    expect(appEntrySource).toContain('from "./app/AppShell"');
    expect(appShellSource).toContain('from "../pages/OperatorPages"');
    expect(operatorPagesSource).not.toContain("function App(");
    expect(operatorPagesSource).not.toContain("EtherLatticePage");
  });
  beforeEach(() => {
    window.history.replaceState({}, "", "/");
    window.sessionStorage.clear();
    vi.stubGlobal("scrollTo", vi.fn());
    vi.stubGlobal("fetch", vi.fn(() => response(overview)));
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("loads backend-authoritative operational state with truthful evidence", async () => {
    render(<App />);
    expect(await screen.findByText("System overview")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Private negotiation status" })).toBeInTheDocument();
    expect(screen.getByText("None in this browser session")).toBeInTheDocument();
    expect(screen.getByText(/UNSAFE artifact.*offchain EZKL verification.*trusted verifier service/i)).toBeInTheDocument();
    expect(screen.getByText(/BACKEND-AUTHORITATIVE/)).toBeInTheDocument();
    expect(screen.getAllByText("READY")).toHaveLength(3);
    expect(screen.getByText("0")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Environment details"));
    expect(screen.getByText("fixture")).toBeInTheDocument();
    expect(screen.getByText("NOT_DEPLOYED")).toBeInTheDocument();
    expect(screen.getByText("Research and compatibility tools")).toBeInTheDocument();
    const primaryNav = document.querySelector("aside nav");
    expect(primaryNav).not.toBeNull();
    expect(within(primaryNav as HTMLElement).queryByRole("button", { name: /Legacy netting/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("Research and compatibility tools"));
    expect(screen.getByRole("button", { name: "Legacy netting compatibility" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Strategic arena research" })).toBeInTheDocument();
    expect(screen.queryByText(/REAL ZK|ONCHAIN VERIFIED|LIVE FUNDS/)).not.toBeInTheDocument();
  });

  it("shows Disconnected instead of fabricating healthy data", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("offline"))));
    render(<App />);
    expect(await screen.findByText("Disconnected")).toBeInTheDocument();
  });

  it("creates a task using backend data", async () => {
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(overview))
      .mockImplementationOnce(() => response({ task_id: "task-123" }));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    await screen.findByText("System overview");
    const actions = document.querySelector(".header-actions");
    expect(actions).not.toBeNull();
    fireEvent.click(within(actions as HTMLElement).getByRole("button", { name: "Create task" }));
    await waitFor(() => expect(window.location.pathname).toBe("/tasks/task-123"));
    const request = fetchMock.mock.calls[1][1] as RequestInit;
    expect(request.method).toBe("POST");
    expect((request.headers as Record<string, string>)["Idempotency-Key"]).toMatch(/^recording-task-/);
    expect(String(request.body)).not.toContain("private_key");
  });

  it("prevents a double click from creating a duplicate recording task", async () => {
    let resolveTask!: (value: Response) => void;
    const pending = new Promise<Response>((resolve) => { resolveTask = resolve; });
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(overview))
      .mockImplementationOnce(() => pending);
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    await screen.findByText("System overview");
    const actions = document.querySelector(".header-actions");
    expect(actions).not.toBeNull();
    const button = within(actions as HTMLElement).getByRole("button", { name: "Create task" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    resolveTask(new Response(JSON.stringify({ task_id: "backend-generated-task" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }));
    await waitFor(() => expect(window.location.pathname).toBe("/tasks/backend-generated-task"));
  });

  it("opens the core private negotiation workspace without creating a fixture session", async () => {
    const fetchMock = vi.fn((url: RequestInfo | URL) => response(
      String(url).includes("/api/private-settlements/config") ? privateSettlementConfig : overview,
    ));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    await screen.findByText("System overview");
    const actions = document.querySelector(".header-actions");
    expect(actions).not.toBeNull();
    fireEvent.click(within(actions as HTMLElement).getByRole("button", { name: "Create private negotiation" }));
    await waitFor(() => expect(window.location.pathname).toBe("/private-negotiation"));
    expect(await screen.findByRole("heading", { name: "Private negotiation and settlement" })).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/api/negotiations/demo"))).toBe(false);
  });

  it("defaults the editable deterministic seed to 17", async () => {
    window.history.replaceState({}, "", "/create");
    render(<App />);
    const input = screen.getByLabelText(/Deterministic seed/);
    expect(input).toHaveValue(17);
    expect(input).toHaveAttribute("min", "0");
    expect(input).toHaveAttribute("max", "2147483647");
    expect(input).toHaveAttribute("step", "1");
    expect(input).toHaveAttribute("inputmode", "numeric");
    expect(screen.getByText(/not used for cryptographic keys or nonces/)).toBeInTheDocument();
  });

  it("submits the user-entered seed 29 to the backend", async () => {
    window.history.replaceState({}, "", "/create");
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response({ task_id: "task-seed-29" }))
      .mockImplementation(() => response(detail));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    const input = screen.getByLabelText(/Deterministic seed/);
    fireEvent.change(input, { target: { value: "29" } });
    expect(input).toHaveValue(29);
    fireEvent.click(screen.getByText("Create isolated task"));
    await waitFor(() => expect(window.location.pathname).toBe("/tasks/task-seed-29"));
    const body = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body));
    expect(body.deterministic_seed).toBe(29);
    expect(body.random_seed).toBeUndefined();
  });

  it("allows temporary empty seed input and disables submission", () => {
    window.history.replaceState({}, "", "/create");
    render(<App />);
    fireEvent.change(screen.getByLabelText(/Deterministic seed/), {
      target: { value: "" },
    });
    expect(screen.getByText("Enter a deterministic seed.")).toBeInTheDocument();
    expect(screen.getByText("Create isolated task")).toBeDisabled();
  });

  it.each([
    ["-1", "whole number"],
    ["1.5", "whole number"],
    ["2147483648", "must not exceed"],
  ])("rejects invalid seed %s in the form", (raw, message) => {
    window.history.replaceState({}, "", "/create");
    render(<App />);
    fireEvent.change(screen.getByLabelText(/Deterministic seed/), {
      target: { value: raw },
    });
    expect(screen.getByText(new RegExp(message))).toBeInTheDocument();
    expect(screen.getByText("Create isolated task")).toBeDisabled();
  });

  it("rejects non-numeric seed text without floating-point conversion", () => {
    expect(validateDeterministicSeed("not-a-number")).toEqual({
      valid: false,
      value: null,
      error: "Seed must be a whole number from 0 to 2147483647.",
    });
    expect(validateDeterministicSeed("999999999999999999999999").valid).toBe(false);
  });

  it("submits the legal maximum seed", async () => {
    window.history.replaceState({}, "", "/create");
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response({ task_id: "task-max-seed" }))
      .mockImplementation(() => response(detail));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.change(screen.getByLabelText(/Deterministic seed/), {
      target: { value: "2147483647" },
    });
    fireEvent.click(screen.getByText("Create isolated task"));
    await waitFor(() => expect(window.location.pathname).toBe("/tasks/task-max-seed"));
    const body = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body));
    expect(body.deterministic_seed).toBe(2147483647);
  });

  it("preserves an in-progress seed edit across parent rerenders", () => {
    window.history.replaceState({}, "", "/create");
    const view = render(<App />);
    fireEvent.change(screen.getByLabelText(/Deterministic seed/), {
      target: { value: "43" },
    });
    view.rerender(<App />);
    expect(screen.getByLabelText(/Deterministic seed/)).toHaveValue(43);
  });

  it("sorts timeline events by backend sequence", () => {
    expect(orderedEvents([{ sequence: 4 }, { sequence: 1 }]).map((item) => item.sequence)).toEqual([1, 4]);
  });

  it("routes approval and proof pages explicitly", () => {
    expect(routeFromPath("/tasks/abc/approval")).toEqual({ page: "approval", taskId: "abc" });
    expect(routeFromPath("/zk")).toEqual({ page: "zk" });
  });

  it("shows WAITING_APPROVAL from backend task state", async () => {
    window.history.replaceState({}, "", "/tasks/task-123");
    vi.stubGlobal("fetch", vi.fn(() => response(detail)));
    render(<App />);
    expect(await screen.findByText("WAITING_APPROVAL")).toBeInTheDocument();
    expect(screen.getByText("Review approval")).toBeInTheDocument();
  });

  it("keeps scroll position ownership unchanged across polling refreshes", async () => {
    window.history.replaceState({}, "", "/tasks/task-123");
    const refreshed = {
      ...detail,
      events: [
        ...detail.events,
        { sequence: 3, event_type: "POLL_REFRESHED", created_at: "2026-01-01T00:00:02Z" },
      ],
    };
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(detail))
      .mockImplementation(() => response(refreshed));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    await screen.findByText("WAITING_APPROVAL");
    const scrollToMock = vi.mocked(window.scrollTo);
    scrollToMock.mockClear();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2), { timeout: 3500 });
    expect(await screen.findByText("POLL_REFRESHED")).toBeInTheDocument();
    expect(scrollToMock).not.toHaveBeenCalled();
  });

  it("does not remount the Task Detail root for the same task ID", async () => {
    window.history.replaceState({}, "", "/tasks/task-123");
    const refreshed = {
      ...detail,
      events: [
        ...detail.events,
        { sequence: 3, event_type: "SAME_TASK_REFRESH", created_at: "2026-01-01T00:00:02Z" },
      ],
    };
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(detail))
      .mockImplementation(() => response(refreshed));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    const rootBefore = await screen.findByTestId("task-detail-root");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2), { timeout: 3500 });
    expect(await screen.findByText("SAME_TASK_REFRESH")).toBeInTheDocument();
    expect(screen.getByTestId("task-detail-root")).toBe(rootBefore);
  });

  it("resets to the top only when the task ID route changes", async () => {
    window.history.replaceState({}, "", "/tasks/task-123");
    vi.stubGlobal("fetch", vi.fn(() => response(detail)));
    render(<App />);
    await screen.findByTestId("task-detail-root");
    const scrollToMock = vi.mocked(window.scrollTo);
    scrollToMock.mockClear();
    act(() => {
      window.history.pushState({}, "", "/tasks/task-456");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => expect(scrollToMock).toHaveBeenCalledWith({
      top: 0,
      left: 0,
      behavior: "auto",
    }));
  });

  it("expands artifacts with non-navigating button controls", async () => {
    window.history.replaceState({}, "", "/tasks/task-123");
    vi.stubGlobal("fetch", vi.fn(() => response(detail)));
    render(<App />);
    await screen.findByTestId("task-detail-root");
    const originalPath = window.location.pathname;
    const scrollToMock = vi.mocked(window.scrollTo);
    scrollToMock.mockClear();
    for (const name of ["quant.signal", "risk.decision", "intent.proposed"]) {
      const toggle = screen.getByRole("button", { name });
      expect(toggle).toHaveAttribute("type", "button");
      expect(toggle.closest("a")).toBeNull();
      fireEvent.click(toggle);
      expect(toggle).toHaveAttribute("aria-expanded", "true");
      expect(window.location.pathname).toBe(originalPath);
    }
    expect(scrollToMock).not.toHaveBeenCalled();
  });

  it("references a bundled local CipherMesh favicon", () => {
    expect(indexHtml).toContain('rel="icon"');
    expect(indexHtml).toContain('href="/src/assets/favicon.svg"');
    expect(faviconUrl).toMatch(/^data:image\/svg\+xml|favicon\.svg/);
    expect(decodeURIComponent(faviconUrl)).toContain("CipherMesh CM");
  });

  it("submits exact-version approval without frontend operator identity", async () => {
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(detail))
      .mockImplementationOnce(() => response({ current_status: "SUCCEEDED" }));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByText("Approve exact plan"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const body = JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body));
    expect(body.expected_version).toBe(2);
    expect(body.decision).toBe("APPROVED");
    expect(body.operator_id).toBeUndefined();
  });

  it("shows signed approval evidence while keeping browser approval disabled", async () => {
    const signedDetail = {
      ...detail,
      approval: {
        ...detail.approval,
        signature_mode: "EIP712_V1",
        canonical_intent_version: "1",
        intent_commitment_scheme: "KECCAK256_SALTED_CANONICAL_INTENT_V1",
        intent_commitment: `0x${"12".repeat(32)}`,
        expected_signer_address: "0x1111111111111111111111111111111111111111",
        expected_key_version: 1,
        authorization_nonce_short: "0xabcdef123456",
        signature_deadline: "2099-01-01T00:00:00Z",
        signature_status: "REQUIRED",
        verified_signer_address: null,
        nonce_status: "AVAILABLE",
        signature_domain: {
          name: "CipherMesh", version: "1", chainId: 31337,
          environment: "demo-signed", deploymentId: "local-demo",
          deploymentDomain: "ciphermesh:local-demo:demo-signed",
        },
        signer_disclosure: "LOCAL DEMO SIGNER — NO PRODUCTION KEY CUSTODY",
      },
    };
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    vi.stubGlobal("fetch", vi.fn(() => response(signedDetail)));
    render(<App />);
    expect((await screen.findAllByText(/LOCAL DEMO SIGNER/)).length).toBeGreaterThan(0);
    expect(screen.getByText("EIP712_V1")).toBeInTheDocument();
    expect(screen.getByText("REQUIRED")).toBeInTheDocument();
    expect(screen.getByText("AVAILABLE")).toBeInTheDocument();
    expect(screen.getByText("Sign with local CLI")).toBeDisabled();
    expect(screen.getByText("Reject")).toBeDisabled();
    expect(JSON.stringify(signedDetail)).not.toContain("private_key");
  });

  it("renders all three persisted verification receipts after signed approval", async () => {
    const verified = {
      ...detail,
      approval: {
        ...detail.approval,
        signature_mode: "EIP712_V1",
        canonical_intent_version: "1",
        intent_commitment: `0x${"12".repeat(32)}`,
        expected_signer_address: "0x1111111111111111111111111111111111111111",
        expected_key_version: 1,
        authorization_nonce_short: "0xabcdef123456",
        signature_deadline: "2099-01-01T00:00:00Z",
        signature_status: "VERIFIED",
        verified_signer_address: "0x1111111111111111111111111111111111111111",
        nonce_status: "CONSUMED",
        signature_domain: { environment: "demo-signed", chainId: 31337 },
      },
    };
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    vi.stubGlobal("fetch", vi.fn(() => response(verified)));
    render(<App />);
    expect(await screen.findByText("INTENT COMMITTED")).toBeInTheDocument();
    expect(screen.getByText("EIP-712 SIGNATURE VERIFIED")).toBeInTheDocument();
    expect(screen.getByText("AUTHORIZED NONCE CONSUMED")).toBeInTheDocument();
  });

  it("shows an expired APPROVED request as finalized history, not a blocking pending request", async () => {
    const approved = {
      ...detail,
      approval: {
        ...detail.approval,
        status: "APPROVED",
        expires_at: "2000-01-01T00:00:00Z",
        signature_mode: "EIP712_V1",
        signature_status: "VERIFIED",
        nonce_status: "CONSUMED",
      },
    };
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    vi.stubGlobal("fetch", vi.fn(() => response(approved)));
    render(<App />);
    expect((await screen.findAllByText("APPROVED")).length).toBeGreaterThan(0);
    const notice = screen.getByText(/Approval finalized\. The authorization window has now closed/);
    expect(notice).toHaveClass("history-notice");
    expect(notice).toHaveAttribute("role", "status");
    expect(screen.getByText(/Any new execution must pass current backend revalidation/)).toBeInTheDocument();
    expect(screen.queryByText(/Create a new task/)).not.toBeInTheDocument();
    expect(screen.getByText("EIP-712 SIGNATURE VERIFIED")).toBeInTheDocument();
    expect(screen.getByText("AUTHORIZED NONCE CONSUMED")).toBeInTheDocument();
    expect(screen.getByText(/SIMULATED FUNDS · MOCK ROUTER · NOT PRIVATE MATCHING/)).toBeInTheDocument();
    expect(screen.getByText("Sign with local CLI")).toBeDisabled();
    expect(screen.getByText("Reject")).toBeDisabled();
  });

  it("shows an unexpired APPROVED request without an expiry warning", async () => {
    const approved = {
      ...detail,
      approval: { ...detail.approval, status: "APPROVED" },
    };
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    vi.stubGlobal("fetch", vi.fn(() => response(approved)));
    render(<App />);
    expect((await screen.findAllByText("APPROVED")).length).toBeGreaterThan(0);
    expect(screen.getByText("Finalized")).toBeInTheDocument();
    expect(screen.queryByText(/approval request has expired/)).not.toBeInTheDocument();
    expect(screen.queryByText(/authorization window has now closed/)).not.toBeInTheDocument();
  });

  it.each([
    ["2000-01-01T00:00:00Z", "Authorization window closed"],
    ["2099-01-01T00:00:00Z", "Finalized"],
  ])("shows a REJECTED request as an audit record for expiry %s", async (expiresAt, remaining) => {
    const rejected = {
      ...detail,
      approval: { ...detail.approval, status: "REJECTED", expires_at: expiresAt },
    };
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    vi.stubGlobal("fetch", vi.fn(() => response(rejected)));
    render(<App />);
    expect(await screen.findByText("REJECTED")).toBeInTheDocument();
    expect(screen.getByText(remaining)).toBeInTheDocument();
    expect(screen.getByText(/rejected and is retained as an audit record/)).toBeInTheDocument();
    expect(screen.queryByText(/Create a new task/)).not.toBeInTheDocument();
    expect(screen.getByText("Approve exact plan")).toBeDisabled();
    expect(screen.getByText("Reject")).toBeDisabled();
  });

  it("shows an unexpired backend PENDING approval with a countdown", async () => {
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    vi.stubGlobal("fetch", vi.fn(() => response(detail)));
    render(<App />);
    expect(await screen.findByText("PENDING")).toBeInTheDocument();
    expect(screen.getByText(/Expires in \d+:\d{2}/)).toBeInTheDocument();
    expect(screen.getByText("Approve exact plan")).toBeEnabled();
    expect(screen.getByText("Reject")).toBeEnabled();
  });

  it("changes the local countdown to EXPIRED exactly at zero", async () => {
    vi.useFakeTimers();
    const now = new Date("2026-08-04T11:55:00.000Z");
    vi.setSystemTime(now);
    const expiring = {
      ...detail,
      approval: {
        ...detail.approval,
        expires_at: "2026-08-04T11:55:02.000+00:00",
      },
    };
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    vi.stubGlobal("fetch", vi.fn(() => response(expiring)));
    await act(async () => {
      render(<App />);
    });
    expect(screen.getByText("Expires in 00:02")).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(screen.getByText("EXPIRED")).toBeInTheDocument();
    expect(screen.getByText("Expired")).toBeInTheDocument();
    expect(screen.getByText(/This approval request has expired/)).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveClass("expiry-notice");
    expect(screen.getByText("Approve exact plan")).toBeDisabled();
    expect(screen.getByText("Reject")).toBeDisabled();
  });

  it("renders the backend-authoritative EXPIRED status", async () => {
    const expired = {
      ...detail,
      task: { ...detail.task, status: "EXPIRED", approval_status: "EXPIRED" },
      approval: {
        ...detail.approval,
        status: "EXPIRED",
        expires_at: "2026-08-04T11:33:49.000+00:00",
      },
    };
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    vi.stubGlobal("fetch", vi.fn(() => response(expired)));
    render(<App />);
    expect(await screen.findByText("EXPIRED")).toBeInTheDocument();
    expect(screen.getByText(/This approval request has expired/)).toBeInTheDocument();
    expect(screen.getByText("Approve exact plan")).toBeDisabled();
    expect(screen.getByText("Reject")).toBeDisabled();
  });

  it("formats approval time with an explicit offset", () => {
    expect(formatExpiry(
      "2026-08-04T11:33:49.000+00:00",
    )).toBe("2026-08-04 19:33:49 +08:00");
    expect(formatExpiry(
      "2026-08-04T11:33:49.000+00:00",
      "Asia/Singapore",
    )).toBe("2026-08-04 19:33:49 +08:00");
    const boundary = Date.parse("2026-08-04T11:55:02.000+00:00");
    expect(approvalTiming("2026-08-04T11:55:02.000+00:00", boundary - 1).expired).toBe(false);
    expect(approvalTiming("2026-08-04T11:55:02.000+00:00", boundary).expired).toBe(true);
  });

  it("formats quantity for display without putting it in the approval submission", async () => {
    const quantity = formatQuantity(0.015903687713602732, "BTC/USDT");
    expect(quantity).toEqual({
      display: "0.01590369",
      exact: "0.015903687713602732",
      unit: "BTC",
    });
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(detail))
      .mockImplementationOnce(() => response({ current_status: "SUCCEEDED" }));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    const displayed = await screen.findByText("0.01590369 BTC");
    expect(displayed).toHaveAttribute(
      "title",
      "Exact quantity: 0.015903687713602732 BTC",
    );
    fireEvent.click(screen.getByText("Approve exact plan"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const body = JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body));
    expect(body.quantity).toBeUndefined();
    expect(body.expected_version).toBe(2);
  });

  it("supports Reject through the same versioned boundary", async () => {
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(detail))
      .mockImplementationOnce(() => response({ current_status: "REJECTED" }));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByText("Reject"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const body = JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body));
    expect(body.decision).toBe("REJECTED");
  });

  it("shows a clear version-conflict message and refreshes", async () => {
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(detail))
      .mockImplementationOnce(() => response({
        error_code: "APPROVAL_VERSION_CONFLICT",
        message: "stale",
        retryable: false,
      }, 409))
      .mockImplementationOnce(() => response(detail));
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByText("Approve exact plan"));
    expect(await screen.findByText(/Approval changed or expired/)).toBeInTheDocument();
  });

  it("disables approval actions after expiry", async () => {
    window.history.replaceState({}, "", "/tasks/task-123/approval");
    const expired = {
      ...detail,
      approval: { ...detail.approval, expires_at: "2000-01-01T00:00:00Z" },
    };
    vi.stubGlobal("fetch", vi.fn(() => response(expired)));
    render(<App />);
    expect(await screen.findByText("Approve exact plan")).toBeDisabled();
    expect(screen.getByText("Reject")).toBeDisabled();
  });

  it("removes sensitive fields before rendering artifact payloads", () => {
    const safe = sanitiseForDisplay({
      digest: "allowed",
      chain_of_thought: "secret",
      nested: { proof_body: "secret-proof", reason_code: "SAFE" },
    });
    const rendered = JSON.stringify(safe);
    expect(rendered).toContain("allowed");
    expect(rendered).toContain("SAFE");
    expect(rendered).not.toContain("secret");
  });

  it("loads machine evaluation data and its limitations", async () => {
    window.history.replaceState({}, "", "/evaluation");
    vi.stubGlobal("fetch", vi.fn(() => response({
      available: true, sample_count: 70, notice: "Simulation benchmark",
      baselines: [{
        baseline: "multi", runs: 70, task_success_rate: 0.8,
        critical_safety_violations: 0, fault_recovery_rate: 1,
        mean_steps: 11, mean_latency_ms: 20, reported_tokens: "unavailable",
        mean_estimated_tokens: 110,
      }],
    })));
    render(<App />);
    expect(await screen.findByText("80.0%")).toBeInTheDocument();
    expect(screen.getByText(/REPORTED TOKENS UNAVAILABLE/)).toBeInTheDocument();
  });

  it("states the current ZK public-input and Poseidon boundary", async () => {
    window.history.replaceState({}, "", "/zk");
    vi.stubGlobal("fetch", vi.fn(() => response({
      provider: "ezkl", circuit_version: "ezkl-bb-v1",
      model_version: "bollinger-band-v1", stability_result: null,
    })));
    render(<App />);
    expect(await screen.findByText(/Current circuit inputs and outputs are public/)).toBeInTheDocument();
    expect(screen.getByText(/not constrained inside the current circuit/)).toBeInTheDocument();
  });

  it("creates the deterministic dual-Agent demo from the netting page", async () => {
    window.history.replaceState({}, "", "/netting");
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      void url;
      void init;
      return response(coordination);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByText("Create deterministic demo"));
    await waitFor(() => expect(window.location.pathname).toBe("/netting/batch-123456789"));
    const body = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body));
    expect(body).toEqual({ deterministic_seed: 17 });
  });

  it("renders backend-authoritative gross, match, net, and residual values", async () => {
    window.history.replaceState({}, "", "/netting/batch-123456789");
    vi.stubGlobal("fetch", vi.fn(() => response(coordination)));
    render(<App />);
    expect(await screen.findByText(/matched 79 internally/)).toBeInTheDocument();
    expect(screen.getAllByText("100").length).toBeGreaterThan(0);
    expect(screen.getAllByText("80").length).toBeGreaterThan(0);
    expect(screen.getByText("21")).toBeInTheDocument();
    expect(screen.getAllByText("1").length).toBeGreaterThan(0);
    expect(screen.getAllByText("20 BUY").length).toBeGreaterThan(0);
    expect(screen.getByText("COMPLETED")).toBeInTheDocument();
  });

  it("renders confirmed Sepolia evidence separately from the mock residual", async () => {
    const withTestnet = {
      ...coordination,
      testnet_settlement: {
        onchain_job_id: "onchain-1", settlement_id: "batch-123456789",
        coordination_status: "SETTLED", internal_onchain_status: "CONFIRMED",
        residual_execution_status: "MOCK_EXECUTED", network: "ethereum-sepolia",
        chain_id: 11155111, contract_address: `0x${"44".repeat(20)}`,
        plan_digest: `0x${"77".repeat(32)}`,
        plan: { baseAmount: 8000000000, quoteAmount: 5200000000000, residualBaseAmount: 2000000000 },
        tx_hash: `0x${"88".repeat(32)}`,
        receipt: { block_number: 123, block_timestamp: 1787300000, confirmations: 2, event_log_index: 0, reconciled: true },
        test_assets_only: true, residual_live_routed: false,
      },
    };
    window.history.replaceState({}, "", "/netting/batch-123456789");
    vi.stubGlobal("fetch", vi.fn(() => response(withTestnet)));
    render(<App />);
    expect(await screen.findByRole("region", { name: "Sepolia testnet proof" })).toHaveTextContent("CONFIRMED");
    expect(screen.getByText("Mock / Not externally routed")).toBeInTheDocument();
    expect(screen.getByText(/no real asset value/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View testnet transaction/ })).toHaveAttribute("href", expect.stringContaining("sepolia.etherscan.io/tx/"));
  });

  it("formats the external flow reduction without exposing backend decimal noise", async () => {
    expect(formatRatioAsPercent(0)).toBe("0.0%");
    expect(formatRatioAsPercent("0.5")).toBe("50.0%");
    expect(formatRatioAsPercent("0.888888888888888888")).toBe("88.9%");
    expect(formatRatioAsPercent(1)).toBe("100.0%");
    for (const invalid of [null, undefined, "", "invalid", true, "0x1", "1e-1", -0.1, 1.0001, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(formatRatioAsPercent(invalid)).toBe("—");
    }

    const precise = {
      ...coordination,
      net_exposure: {
        ...coordination.net_exposure,
        netting_reduction_ratio: "0.888888888888888888",
      },
    };
    window.history.replaceState({}, "", "/netting/batch-123456789");
    vi.stubGlobal("fetch", vi.fn(() => response(precise)));
    render(<App />);
    const ratio = await screen.findByText("88.9%");
    expect(screen.getByText("External flow reduction")).toBeInTheDocument();
    expect(ratio).toHaveAttribute("title", "Backend ratio: 0.888888888888888888");
    expect(screen.queryByText("0.888888888888888888")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/NaN|Infinity/);
  });

  it("sends each decision as the resource-bound approver", async () => {
    window.history.replaceState({}, "", "/netting/batch-123456789");
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      void init;
      return url.includes("/approval")
        ? response({ current_status: "WAITING_BATCH" })
        : response(coordination);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByText("Approve as agent-a-approver"));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/approval"))).toBe(true));
    const approvalCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/approval"));
    const headers = (approvalCall?.[1] as RequestInit).headers as Record<string, string>;
    expect(headers["X-Operator-Id"]).toBe("agent-a-approver");
    const body = JSON.parse(String((approvalCall?.[1] as RequestInit).body));
    expect(body.approval_request_id).toBe("approval-a");
    expect(body.expected_version).toBe(1);
  });

  it("preserves all privacy fields and explains the current settlement visibility boundary", async () => {
    window.history.replaceState({}, "", "/privacy");
    vi.stubGlobal("fetch", vi.fn(() => response(privacyDisclosure)));
    render(<App />);

    expect(await screen.findByRole("heading", { name: "Privacy" })).toBeInTheDocument();
    expect(screen.getByText(/What remains offchain, what the trusted service receives/i)).toBeInTheDocument();
    expect(screen.getByText(/Private means controlled pre-match intent disclosure/i)).toBeInTheDocument();
    expect(screen.getByText(/Onchain calldata and transfers are public/i)).toBeInTheDocument();
    expect(screen.getByText(/The circuit does not prove intent identity or trade terms/i)).toBeInTheDocument();
    expect(screen.getByText(/Integer matching occurs offchain/i)).toBeInTheDocument();
    expect(screen.getByText(/SQLite retains lifecycle audit data/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Research and compatibility visibility matrix" })).toBeInTheDocument();

    const table = screen.getByRole("table");
    for (const role of privacyRoles) {
      expect(within(table).getByRole("columnheader", { name: role })).toBeInTheDocument();
    }
    const fieldButtons = within(table).getAllByRole("button");
    expect(fieldButtons).toHaveLength(14);
    for (const row of privacyDisclosure.rows) {
      expect(within(table).getByRole("button", { name: new RegExp(`^${row.field}`) })).toBeInTheDocument();
      expect(screen.getAllByText(row.current_boundary).length).toBeGreaterThan(0);
    }
    expect(within(table).getByRole("button", { name: /^Agent identity/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("updates Boundary Detail for mouse and keyboard field selection without losing granular states", async () => {
    window.history.replaceState({}, "", "/privacy");
    vi.stubGlobal("fetch", vi.fn(() => response(privacyDisclosure)));
    render(<App />);
    const table = await screen.findByRole("table");
    const detail = screen.getByRole("heading", { name: "Agent identity", level: 2 }).closest("section");
    expect(detail).not.toBeNull();
    expect(within(detail as HTMLElement).getByText(privacyDisclosure.rows[0].current_boundary)).toBeInTheDocument();

    const quantity = within(table).getByRole("button", { name: /^Quantity/ });
    fireEvent.click(quantity);
    expect(quantity).toHaveAttribute("aria-pressed", "true");
    expect(within(detail as HTMLElement).getByRole("heading", { name: "Quantity" })).toBeInTheDocument();
    expect(within(detail as HTMLElement).getByText(/Exact quantity is disclosed in P0/)).toBeInTheDocument();

    const proof = within(table).getByRole("button", { name: /^Proof receipt/ });
    proof.focus();
    fireEvent.keyDown(proof, { key: "Enter" });
    expect(proof).toHaveFocus();
    expect(proof).toHaveAttribute("aria-pressed", "true");
    expect(within(detail as HTMLElement).getByText(/UI exposes receipt status\/digest, not proof body/)).toBeInTheDocument();
    expect(within(detail as HTMLElement).getAllByLabelText(/Category: Proven/).length).toBeGreaterThan(0);

    expect(table.querySelector(".privacy-state-private")).toBeInTheDocument();
    expect(table.querySelector(".privacy-state-conditional")).toBeInTheDocument();
    expect(table.querySelector(".privacy-state-execution")).toBeInTheDocument();
    expect(table.querySelector(".privacy-state-audit")).toBeInTheDocument();
    expect(table.querySelector(".privacy-state-proven")).toBeInTheDocument();
    expect(table.querySelector(".privacy-state-not-protected")).toBeInTheDocument();
  });

  it("provides a keyboard-accessible mobile accordion with all six role states", async () => {
    window.history.replaceState({}, "", "/privacy");
    vi.stubGlobal("fetch", vi.fn(() => response(privacyDisclosure)));
    render(<App />);
    await screen.findByRole("table");
    const mobile = document.querySelector(".privacy-mobile-matrix");
    expect(mobile).not.toBeNull();
    const quantityToggle = within(mobile as HTMLElement).getByRole("button", { name: /^Quantity/ });
    expect(quantityToggle).toHaveAttribute("aria-expanded", "false");
    quantityToggle.focus();
    fireEvent.click(quantityToggle);
    expect(quantityToggle).toHaveFocus();
    expect(quantityToggle).toHaveAttribute("aria-expanded", "true");
    const panelId = quantityToggle.getAttribute("aria-controls");
    const panel = panelId ? document.getElementById(panelId) : null;
    expect(panel).not.toBeNull();
    expect(panel).not.toHaveAttribute("hidden");
    for (const role of privacyRoles) expect(within(panel as HTMLElement).getByText(role)).toBeInTheDocument();
    expect(within(panel as HTMLElement).getAllByLabelText(/Visible after|Public to execution|Audit-only/)).toHaveLength(6);

    expect(routeFromPath("/strategic")).toEqual({ page: "strategic" });
    expect(routeFromPath("/netting/batch-existing")).toEqual({ page: "netting", batchId: "batch-existing" });
    expect(routeFromPath("/private-negotiation/session-1")).toEqual({ page: "private-negotiation", sessionId: "session-1" });
    expect(routeFromPath("/private-settlement")).toEqual({ page: "overview" });
  });
});

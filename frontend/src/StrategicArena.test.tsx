import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App, routeFromPath } from "./App";
import { StrategicArena } from "./StrategicArena";
import type { StrategicArenaData } from "./api";
import strategicStyles from "./styles.css?raw";

const digest = (letter: string) => `0x${letter.repeat(64)}`;

const authority = (principal: string, agent: string, side: "BUY" | "SELL", ask: string, reliability: string) => ({
  role: side === "BUY" ? "BUYER" as const : "SELLER" as const,
  principal_id: principal,
  agent_id: agent,
  side,
  quantity: side === "BUY" ? "100" : "80",
  limit_price: ask,
  reliability,
  failure_cost_per_unit: reliability === "0.55" ? "2" : "0.1",
  min_fill_quantity: "80",
  max_external_quantity: side === "BUY" ? "20" : "0",
  fill_policy: "PARTIAL_OK",
  mandate_signature_verified: true,
  intent_signature_verified: true,
  mandate_signer: `0x${"1".repeat(40)}`,
  intent_signer: `0x${"2".repeat(40)}`,
  mandate_digest: digest("a"),
  intent_envelope_digest: digest("b"),
  proposal_commitment: digest("c"),
  proposal_nonce: `proposal-nonce-${principal}`,
  round_nonce: `round-nonce-${principal}`,
  oracle_id: "fixture-oracle-1",
  max_oracle_age_seconds: 120,
  max_oracle_drift_bps: 100,
  mandate_expires_at: 2000000000,
});

const arena: StrategicArenaData = {
  scenario: "finalist",
  deterministic_seed: 17,
  round_id: "innovatex-final-strategic-17",
  execution_scope: "DETERMINISTIC_SANDBOX",
  settlement_effect: "NONE",
  authoritative_for_funds: false,
  tags: { simulation_only: true, fixture_keys_only: true, no_real_funds: true, no_real_router: true, no_real_settlement: true },
  buyer: authority("agent-a-principal", "agent-a", "BUY", "101", "0.99"),
  sellers: [
    authority("agent-b-principal", "agent-b", "SELL", "99", "0.98"),
    authority("agent-c-principal", "agent-c", "SELL", "98.7", "0.55"),
  ],
  comparison: {
    active_mode: "GOVERNED",
    explanation: "Same input, different ranking objective.",
    price_only: {
      mode: "PRICE_ONLY", mechanism: "price_only_baseline",
      selected_seller: "agent-c-principal", selected_seller_proposal_id: "proposal-c-sell",
      decision_reason: "Seller C has the lower declared ask.", internal_match: "80", residual_buy: "20",
      external_quantity_avoided: "160", external_flow_reduction: "88.9%",
      external_flow_reduction_formula: "(100 + 80 - 20) / (100 + 80) = 160 / 180 = 88.9%",
      gross_declared_surplus: "184", expected_failure_cost: "160",
      risk_adjusted_surplus: "154.4", result_digest: digest("d"),
    },
    governed: {
      mode: "GOVERNED", mechanism: "governed_strategic",
      selected_seller: "agent-b-principal", selected_seller_proposal_id: "proposal-b-sell",
      decision_reason: "Seller B has the higher risk-adjusted surplus.", internal_match: "80", residual_buy: "20",
      external_quantity_avoided: "160", external_flow_reduction: "88.9%",
      external_flow_reduction_formula: "(100 + 80 - 20) / (100 + 80) = 160 / 180 = 88.9%",
      gross_declared_surplus: "160", expected_failure_cost: "8",
      risk_adjusted_surplus: "301.52", result_digest: digest("e"),
    },
  },
  oracle: {
    oracle_id: "fixture-oracle-1", coordination_epoch: 17, coordination_price: "100",
    coordination_digest: digest("f"), execution_epoch: 18, execution_price: "102",
    execution_digest: digest("1"), fresh: true, drift_valid: true, validation_error: null,
  },
  conditional: {
    condition: "PRICE_LIMIT_BREACH", fill_policy: "PARTIAL_OK",
    state: "PARTIAL_INTERNAL_ONLY", accepted: false, failure_code: "PRICE_LIMIT_BREACH",
    authoritative_error: "EXTERNAL_PRICE_LIMIT_EXCEEDED", plan_id: "arena-plan",
    plan_digest: digest("2"), internal_quantity: "80", residual_quantity: "20",
    legs: [], settlement_performed: false,
  },
  flow: [
    { sequence: 1, label: "Signed mandate", status: "VERIFIED", detail: "Principal authority verified." },
    { sequence: 2, label: "Signed intent", status: "VERIFIED", detail: "Agent authority verified." },
    { sequence: 3, label: "Governed coordination", status: "agent-b-principal", detail: "Seller B selected." },
    { sequence: 4, label: "Resource reservation", status: "APPLIED", detail: "Ledger reserved." },
    { sequence: 5, label: "Conditional execution", status: "PARTIAL_INTERNAL_ONLY", detail: "Price limit enforced." },
    { sequence: 6, label: "Ledger transition", status: "INVARIANT_OK", detail: "No settlement." },
  ],
  ledger: [
    { mandate_id: "sandbox-mandate-a", principal_id: "agent-a-principal", total_authorized: "100", before_available: "100", before_reserved: "0", before_allocated: "0", before_consumed: "0", after_available: "20", after_reserved: "0", after_allocated: "80", after_consumed: "0", version: 3, invariant_holds: true },
    { mandate_id: "sandbox-mandate-b", principal_id: "agent-b-principal", total_authorized: "80", before_available: "80", before_reserved: "0", before_allocated: "0", before_consumed: "0", after_available: "0", after_reserved: "0", after_allocated: "80", after_consumed: "0", version: 2, invariant_holds: true },
  ],
  audit: {
    round_id: "innovatex-final-strategic-17", allocation_input_digest: digest("3"),
    price_only_result_digest: digest("d"), governed_result_digest: digest("e"),
    plan_digest: digest("2"), oracle_coordination_digest: digest("f"), oracle_execution_digest: digest("1"),
    participants: [{ principal_id: "agent-a-principal", mandate_id: "sandbox-mandate-a", proposal_id: "proposal-a-buy", mandate_digest: digest("a"), intent_envelope_digest: digest("b"), proposal_commitment: digest("c"), mandate_signer: `0x${"1".repeat(40)}`, intent_signer: `0x${"2".repeat(40)}`, proposal_nonce: "proposal-nonce-a", round_nonce: "round-nonce-a" }],
    resource_versions: { "sandbox-mandate-a": 3 },
    reason_codes: ["GOVERNED", "PRICE_LIMIT_BREACH", "PARTIAL_INTERNAL_ONLY"],
    disclosures: ["SIMULATION ONLY", "FIXTURE KEYS ONLY", "NO REAL SETTLEMENT"],
  },
};

const response = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json" },
}));

describe("Strategic Coordination Arena", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/strategic");
    vi.stubGlobal("fetch", vi.fn(() => response(arena)));
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("remains available as a compatibility route without occupying the primary navigation", async () => {
    expect(routeFromPath("/strategic")).toEqual({ page: "strategic" });
    expect(routeFromPath("/netting/batch-existing")).toEqual({ page: "netting", batchId: "batch-existing" });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Strategic Coordination Arena" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Strategic arena/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Private negotiation/i })).toBeInTheDocument();
  });

  it("keeps all six flow steps and statuses while applying the finalist responsive rules", async () => {
    render(<StrategicArena />);
    await screen.findByText("Verified coordination flow");
    const flow = document.querySelector(".arena-flow");
    expect(flow).not.toBeNull();
    expect(flow?.querySelectorAll("ol > li")).toHaveLength(6);
    for (const step of arena.flow) {
      expect(flow).toHaveTextContent(step.label);
      expect(flow).toHaveTextContent(step.status);
    }
    expect(screen.getByText("CONDITIONAL PREFLIGHT")).toBeInTheDocument();
    expect(screen.getByText("ORACLE BOUNDARY")).toBeInTheDocument();
    expect(strategicStyles).toMatch(/@media \(max-width: 1500px\).*?\.arena-flow ol \{ grid-template-columns: repeat\(3, minmax\(0, 1fr\)\)/s);
    expect(strategicStyles).toMatch(/\.arena-flow li:not\(:last-child\)::after \{ display: none; \}/);
    expect(strategicStyles).toMatch(/\.arena-status \{[^}]*overflow-wrap: normal;[^}]*word-break: normal;[^}]*white-space: nowrap;/);
    expect(strategicStyles).toMatch(/@media \(max-width: 680px\).*?\.arena-flow ol \{ grid-template-columns: 1fr; \}/s);
  });

  it("renders backend-authoritative 80/20/160/88.9 results and signed actors", async () => {
    render(<StrategicArena />);
    expect(await screen.findByText("88.9%")).toBeInTheDocument();
    expect(screen.getByText("Fixture Simulation")).toBeInTheDocument();
    expect(screen.getByText("No Real Funds")).toBeInTheDocument();
    expect(screen.getByText("No Real Settlement")).toBeInTheDocument();
    expect(screen.getByText("External Routed Quantity Reduction: 88.9%")).toBeInTheDocument();
    expect(screen.getByText("External Routed Quantity Reduction: 88.9%").closest(".arena-reduction")).toHaveAttribute(
      "title", "(100 + 80 - 20) / (100 + 80) = 160 / 180 = 88.9%",
    );
    expect(screen.getByText(/Routed quantity reduction, not profit/)).toBeInTheDocument();
    expect(screen.getByText(/READY_TO_COMMIT IS NOT SETTLED/)).toBeInTheDocument();
    expect(screen.getAllByText("Selected: Seller B").length).toBeGreaterThan(0);
    const governedPolicy = screen.getByText("The result follows Buyer A’s signed risk policy.");
    expect(governedPolicy.closest(".arena-allocation")).toHaveTextContent(/Risk-adjusted declared surplus\s+301\.52/);
    expect(screen.getByText(/Internal 80:/).closest("li")).toHaveTextContent("allocated pending settlement");
    expect(screen.getByText(/External residual 20:/).closest("li")).toHaveTextContent("released");
    expect(screen.getByText(/Consumed:/).closest("li")).toHaveTextContent("0");
    expect(screen.getByText("BTC external flow avoided").previousElementSibling).toHaveTextContent("160");
    expect(screen.getAllByText(/agent-b-principal/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/agent-c-principal/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("✓ Mandate signature")).toHaveLength(3);
    expect(document.body.textContent).not.toContain("private_key");
    expect(document.body.textContent).not.toMatch(/guaranteed profit|true social welfare|globally optimal|incentive compatible/i);
  });

  it("sends allocation selector changes to the backend instead of calculating locally", async () => {
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      return response({ ...arena, comparison: { ...arena.comparison, active_mode: body.allocation_mode } });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<StrategicArena />);
    await screen.findByText("88.9%");
    fireEvent.click(screen.getByRole("button", { name: "PRICE ONLY" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const request = JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body));
    expect(request).toMatchObject({ deterministic_seed: 17, allocation_mode: "PRICE_ONLY" });
    expect(screen.getByRole("button", { name: "PRICE ONLY" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByText("Selected: Seller C").length).toBeGreaterThan(0);
    expect(screen.getByText(/Seller C has the lower declared ask/)).toBeInTheDocument();
  });

  it("submits AON and Oracle failure conditions as closed enums", async () => {
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      void url;
      void init;
      return response(arena);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<StrategicArena />);
    await screen.findByText("88.9%");
    fireEvent.change(screen.getByLabelText("Fill policy"), { target: { value: "ALL_OR_NONE" } });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    fireEvent.change(screen.getByLabelText("External condition"), { target: { value: "STALE_ORACLE" } });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    const body = JSON.parse(String((fetchMock.mock.calls[2][1] as RequestInit).body));
    expect(body).toMatchObject({ fill_policy: "ALL_OR_NONE", external_condition: "STALE_ORACLE" });
  });

  it("shows authoritative fail-closed states and zero-mutation ledger output", async () => {
    const failed: StrategicArenaData = {
      ...arena,
      oracle: { ...arena.oracle, fresh: false, validation_error: "ORACLE_SNAPSHOT_STALE" },
      conditional: { ...arena.conditional, condition: "STALE_ORACLE", state: "PREFLIGHT_FAILED", failure_code: "STALE_ORACLE", authoritative_error: "ORACLE_SNAPSHOT_STALE", plan_digest: null, internal_quantity: "0", residual_quantity: "0" },
      ledger: arena.ledger.map((row) => ({ ...row, after_available: row.before_available, after_allocated: "0", version: 0 })),
    };
    vi.stubGlobal("fetch", vi.fn(() => response(failed)));
    render(<StrategicArena />);
    expect((await screen.findAllByText("ORACLE_SNAPSHOT_STALE")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("PREFLIGHT_FAILED").length).toBeGreaterThan(0);
    expect(screen.getByText("STALE_ORACLE")).toBeInTheDocument();
    expect(screen.getAllByText(/100 → 100|80 → 80/).length).toBeGreaterThan(0);
  });

  it("renders a disconnected state without inventing arena results", async () => {
    const fetchMock = vi.fn(() => Promise.reject(new Error("offline")));
    vi.stubGlobal("fetch", fetchMock);
    render(<StrategicArena />);
    expect(await screen.findByRole("alert")).toHaveTextContent("BACKEND_DISCONNECTED");
    expect(screen.queryByText("88.9%")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });

  it("renders AON abort and ready-to-commit resource facts from the API response", async () => {
    const aborted: StrategicArenaData = {
      ...arena,
      conditional: { ...arena.conditional, fill_policy: "ALL_OR_NONE", state: "ABORTED_AND_RELEASED" },
      ledger: arena.ledger.map((row) => ({ ...row, after_available: row.total_authorized, after_reserved: "0", after_allocated: "0" })),
    };
    const ready: StrategicArenaData = {
      ...arena,
      conditional: { ...arena.conditional, fill_policy: "ALL_OR_NONE", condition: "FEASIBLE", state: "READY_TO_COMMIT", accepted: true, failure_code: null, authoritative_error: null },
      ledger: arena.ledger.map((row) => row.principal_id === "agent-a-principal" ? { ...row, after_reserved: "20", after_allocated: "80" } : row),
    };
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => response(aborted))
      .mockImplementationOnce(() => response(ready));
    vi.stubGlobal("fetch", fetchMock);
    const view = render(<StrategicArena />);
    expect((await screen.findByText("Buyer available:")).closest("li")).toHaveTextContent("100");
    expect(screen.getByText("Seller B available:").closest("li")).toHaveTextContent("80");
    expect(screen.getByText("Allocated:").closest("li")).toHaveTextContent("0");
    view.unmount();
    render(<StrategicArena />);
    expect((await screen.findByText("Internal pending:")).closest("li")).toHaveTextContent("80");
    expect(screen.getByText("External residual reserved:").closest("li")).toHaveTextContent("20");
    expect(screen.getByText(/READY_TO_COMMIT IS NOT SETTLED/)).toBeInTheDocument();
  });

  it("exposes accessible selectors and expandable audit evidence", async () => {
    render(<StrategicArena />);
    await screen.findByText("Audit receipt");
    expect(screen.getByRole("group", { name: "Allocation mode" })).toBeInTheDocument();
    expect(screen.getByLabelText("Fill policy")).toBeInTheDocument();
    expect(screen.getByLabelText("External condition")).toBeInTheDocument();
    fireEvent.click(screen.getByText(/View Full audit receipt/));
    expect(screen.getByText(/"resource_versions"/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Copy full audit receipt" })).toHaveAttribute("type", "button");
  });
});

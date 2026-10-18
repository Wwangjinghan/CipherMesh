import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";

const settlementConfig = {
  chainId: 31337,
  settlementContract: "0x2000000000000000000000000000000000000002",
  baseToken: "0x3000000000000000000000000000000000000003",
  quoteToken: "0x4000000000000000000000000000000000000004",
  baseDecimals: 8,
  quoteDecimals: 6,
  pairId: `0x${"11".repeat(32)}`,
  intentPolicyHash: `0x${"22".repeat(32)}`,
  verifierEpoch: 1,
  chainTimestamp: 2_000_000_000,
  intentTtlSeconds: 7200,
  batchTtlSeconds: 7200,
  permitGraceSeconds: 300,
  unsafeEzklOptIn: true,
  environment: "research-testnet",
  proofVerification: "offchain-ezkl",
  artifactCheckMode: "UNSAFE",
  contractVerifiesEzkl: false,
  verifierTrustModel: "trusted-service",
};


const view = {
  session: { session_id: "session-private-17", status: "SETTLED", compatibility_tag: "BTC-USDT-BILATERAL-V1", deadline: 4102444800000 },
  participants: [
    { participant_id: "alice-participant", principal_id: "alice-principal", agent_id: "alice-agent", role: "BUYER", mandate_commitment: `0x${"11".repeat(32)}` },
    { participant_id: "bob-participant", principal_id: "bob-principal", agent_id: "bob-agent", role: "SELLER", mandate_commitment: `0x${"22".repeat(32)}` },
  ],
  offers: [
    { offer_id: "alice-offer", participant_id: "alice-participant", public_quantity: "80", public_price: "30000", asset: "BTC", settlement_asset: "USDT" },
    { offer_id: "bob-offer", participant_id: "bob-participant", public_quantity: "80", public_price: "30000", asset: "BTC", settlement_asset: "USDT" },
  ],
  proofs: [
    { participant_id: "alice-participant", proof_digest: `0x${"33".repeat(32)}`, proof_mode: "FIXTURE", zk_status: "SIMULATED", real_zk_negotiation: false, verified: true },
    { participant_id: "bob-participant", proof_digest: `0x${"44".repeat(32)}`, proof_mode: "FIXTURE", zk_status: "SIMULATED", real_zk_negotiation: false, verified: true },
  ],
  acceptances: [
    { participant_id: "alice-participant", terms_digest: `0x${"55".repeat(32)}`, agent_signer_address: "0x00000000000000000000000000000000000000A1" },
    { participant_id: "bob-participant", terms_digest: `0x${"55".repeat(32)}`, agent_signer_address: "0x00000000000000000000000000000000000000B1" },
  ],
  agreement: { agreement_id: "agreement-17", status: "AGREED", agreed_quantity: "80", agreed_price: "30000", asset: "BTC", settlement_asset: "USDT", terms_digest: `0x${"55".repeat(32)}`, artifact_digest: `0x${"66".repeat(32)}` },
  settlement: { status: "SETTLED", quantity: "80", price: "30000" },
  residual: { residual_id: "residual-17", owner_principal_id: "alice-principal", owner_agent_id: "alice-agent", side: "BUY", quantity: "20", status: "RETURNED_TO_ORIGINATING_AGENT", version: 0 },
  residual_actions: [],
  execution_jobs: [],
  lifecycle: [],
  privacy_boundary: { private_agent_state: "retained locally", ciphermesh_visible_state: "bounded public protocol artifacts", proof_mode: "FIXTURE", zk_status: "SIMULATED", real_zk_negotiation: false },
};

function response(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  }));
}

describe("Private Negotiation product path", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/private-negotiation");
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("hosts the wallet-authorized batch workflow on the primary private negotiation route", async () => {
    vi.stubGlobal("fetch", vi.fn(() => response(settlementConfig)));
    render(<App />);
    expect(screen.getByRole("heading", { name: "Private negotiation and settlement" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Private negotiation/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Proof & trust/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Legacy netting/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Strategic arena/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Private settlement/ })).not.toBeInTheDocument();
    expect(screen.getByText("Demo environment")).toBeInTheDocument();
    expect(screen.getByText("Test assets")).toBeInTheDocument();
    expect(screen.getByText(/Private Batch Settlement.*Atomic DvP/)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Experimental verification boundary" })).toBeInTheDocument();
    expect(screen.getByText("Research/testnet prototype")).toBeInTheDocument();
  });

  it("loads settlement configuration without creating a fixture negotiation session", async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      () => response(settlementConfig),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(String(fetchMock.mock.calls[0]![0])).toContain("/api/private-settlements/config");
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/api/negotiations/demo"))).toBe(false);
    expect(window.location.pathname).toBe("/private-negotiation");
  });

  it("renders product results first and keeps proof truth behind progressive disclosure", async () => {
    window.history.replaceState({}, "", "/private-negotiation/session-private-17");
    vi.stubGlobal("fetch", vi.fn(() => response(view)));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Bilateral agreement workspace" })).toBeInTheDocument();
    const flow = screen.getByRole("region", { name: "Negotiation lifecycle" });
    for (const step of ["Sign", "Propose", "Commit", "Validate", "Allocate", "Settle"]) {
      expect(within(flow).getByText(step)).toBeInTheDocument();
    }
    expect(screen.getByText("80 BTC")).toBeInTheDocument();
    expect(screen.getByText("RESIDUAL · BUY 20")).toBeInTheDocument();
    expect(screen.getByText("Residual control returned to Alice Agent")).toBeInTheDocument();
    expect(screen.getByText("No automatic external execution")).toBeInTheDocument();
    const verification = screen.getByRole("region", { name: "Constraint verification" });
    for (const label of ["Authority constraints", "Private feasibility", "Terms binding", "Freshness and nonce", "Agreement signatures"]) {
      expect(within(verification).getByText(label)).toBeInTheDocument();
    }
    expect(within(verification).getAllByText("VERIFIED")).toHaveLength(4);
    expect(within(verification).getByText("2/2 VERIFIED")).toBeInTheDocument();
    expect(screen.queryByText("proof_mode=FIXTURE · zk_status=SIMULATED · real_zk_negotiation=false")).not.toBeInTheDocument();
    const summary = screen.getByText("View proof details");
    const details = summary.closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(within(details!).getByText("Deterministic fixture")).toBeInTheDocument();
    expect(within(details!).getByText("NegotiationProofProvider")).toBeInTheDocument();
    expect(within(details!).getByText("proof_mode=FIXTURE")).toBeInTheDocument();
    expect(within(details!).getByText("zk_status=SIMULATED")).toBeInTheDocument();
    expect(within(details!).getByText("real_zk_negotiation=false")).toBeInTheDocument();
    fireEvent.click(summary);
    expect(details).toHaveAttribute("open");
    expect(screen.queryByText("31000")).not.toBeInTheDocument();
    expect(screen.queryByText("29000")).not.toBeInTheDocument();
    expect(screen.queryByText("3100000")).not.toBeInTheDocument();
  });

  it("creates a mock job only after Alice explicitly selects residual routing", async () => {
    window.history.replaceState({}, "", "/private-negotiation/session-private-17");
    const routed = {
      ...view,
      residual: { ...view.residual, status: "DIRECT_ROUTE_REQUESTED", version: 1 },
      residual_actions: [{ action_id: "action-17", action: "DIRECT_ROUTE_MOCK", action_digest: `0x${"77".repeat(32)}` }],
      execution_jobs: [{ execution_job_id: "job-17", status: "PENDING", router_mode: "MOCK", source: "EXPLICIT_RESIDUAL_ACTION" }],
    };
    let gets = 0;
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>((url) => {
      if (String(url).includes("/actions")) return response({ action: routed.residual_actions[0], execution_job_id: "job-17" });
      gets += 1;
      return response(gets === 1 ? view : routed);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Route via Mock Adapter" }));
    await waitFor(() => expect(screen.getByText("DIRECT_ROUTE_REQUESTED")).toBeInTheDocument());
    const actionCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/actions"));
    const body = JSON.parse(String((actionCall?.[1] as RequestInit).body));
    expect(body.action).toBe("DIRECT_ROUTE_MOCK");
    expect(body.owner_agent_id).toBe("alice-agent");
    expect(body.expected_residual_version).toBe(0);
    expect(screen.getAllByText("SETTLED").length).toBeGreaterThan(0);
    const execution = screen.getByRole("region", { name: "Residual execution evidence" });
    expect(within(execution).getByText("Execution adapter")).toBeInTheDocument();
    expect(within(execution).getByText("MOCK")).toBeInTheDocument();
    expect(within(execution).getByText("TEST")).toBeInTheDocument();
    expect(within(execution).getByText("1")).toBeInTheDocument();
    expect(within(execution).getByText("PRESERVED")).toBeInTheDocument();
  });

  it("separates the four verification layers on the Proof & trust page", async () => {
    window.history.replaceState({}, "", "/zk");
    vi.stubGlobal("fetch", vi.fn(() => response({
      provider: "fixture",
      circuit_version: "poseidon-v2",
      model_version: "demo-model-v1",
      stability_result: null,
    })));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Proof & trust" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "EZKL proof" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Application intent check" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "BatchPermit" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Settlement contract" })).toBeInTheDocument();
    expect(screen.getByText(/does not prove the intent ID, wallet, direction, quantity/i)).toBeInTheDocument();
    expect(screen.getByText(/These are application checks.*not constraints proved by the EZKL circuit/i)).toBeInTheDocument();
    expect(screen.getByText(/settlement contract does not verify the EZKL proof directly/i)).toBeInTheDocument();
    expect(screen.getByText(/current circuit inputs and outputs are public/i)).toBeInTheDocument();
    expect(screen.getByText(/does not prove LLM correctness/i)).toBeInTheDocument();
  });
});

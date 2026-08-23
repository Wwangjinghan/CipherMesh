import { useEffect, useState } from "react";

import { ApiError, api, type PrivateNegotiationView } from "./api";
import { navigate } from "./app/router";
import { KeyValue, SectionTitle, StateView, StatusPill } from "./shared/components";

const FLOW = ["Sign", "Propose", "Commit", "Validate", "Allocate", "Settle"];

function short(value: string | undefined) {
  return value ? `${value.slice(0, 14)}…` : "not available";
}

export function PrivateNegotiation({ sessionId }: { sessionId?: string }) {
  const [data, setData] = useState<PrivateNegotiationView | null>(null);
  const [loading, setLoading] = useState(Boolean(sessionId));
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async (id: string) => {
    setLoading(true);
    try {
      setData(await api.privateNegotiation(id));
      setError(null);
    } catch (value) {
      setError(value as ApiError);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (sessionId) void load(sessionId);
  }, [sessionId]);

  const create = async () => {
    setBusy(true);
    try {
      const created = await api.createPrivateNegotiationDemo();
      navigate(`/private-negotiation/${created.session.session_id}`);
    } catch (value) {
      setError(value as ApiError);
    } finally {
      setBusy(false);
    }
  };

  const residualAction = async (action: string) => {
    if (!data?.residual) return;
    setBusy(true);
    const route = ["DIRECT_ROUTE_MOCK", "DELEGATE_EDGE_EXECUTION_MOCK"].includes(action);
    const edge = action === "DELEGATE_EDGE_EXECUTION_MOCK";
    try {
      await api.residualAction(data.residual.residual_id, {
        owner_principal_id: data.residual.owner_principal_id,
        owner_agent_id: data.residual.owner_agent_id,
        action,
        action_nonce: `${action.toLowerCase()}-ui-v${data.residual.version}`,
        deadline: 4102444800000,
        expected_residual_version: data.residual.version,
        approved_venues: route ? [edge ? "MOCK_EDGE_NODE" : "MOCK_ADAPTER"] : [],
        maximum_slippage_bps: route ? 50 : 0,
        settlement_recipient: route ? "0x00000000000000000000000000000000000000A1" : null,
        limit_condition_commitment: edge ? data.agreement?.terms_digest : null,
        gas_budget: route ? "0.01" : "0",
        delegated_agent_id: edge ? "replaceable-mock-edge-agent" : null,
      });
      await load(data.session.session_id);
    } catch (value) {
      setError(value as ApiError);
    } finally {
      setBusy(false);
    }
  };

  if (!sessionId && !data) {
    return <main className="negotiation-page">
      <header className="page-header"><div><p className="eyebrow">PRIMARY PRODUCT PATH</p><h1>Private agent negotiation</h1><p>Independently authorized agents negotiate acceptable public terms without exposing their complete private mandates.</p></div></header>
      <div className="negotiation-environment">PRIVATE MANDATES · VERIFIED AGREEMENT · TEST-ASSET ENVIRONMENT</div>
      <section className="panel negotiation-intro">
        <p className="eyebrow">DETERMINISTIC 100 / 80 DEMO</p>
        <h2>Alice Agent and Bob Agent agree bilaterally on 80 units.</h2>
        <p>Every agreement is bound to authority, private feasibility, shared terms, freshness, and two-party consent.</p>
        <p>The agreed portion settles independently. Residual control returns to the originating agent.</p>
        {error && <p className="form-error">{error.code}: {error.message}</p>}
        <button disabled={busy} onClick={() => void create()}>{busy ? "Creating…" : "Open minimal-disclosure demo"}</button>
      </section>
    </main>;
  }

  return <main className="negotiation-page">
    <header className="page-header"><div><p className="eyebrow">PRIVATE NEGOTIATION · {sessionId?.slice(0, 12)}</p><h1>Bilateral agreement workspace</h1><p>CipherMesh verifies and records what the two agents jointly agreed. Authority remains with each Principal.</p></div><StatusPill status={data?.session.status || "LOADING"} /></header>
    <StateView loading={loading} error={error}>{data && <>
      <section className="grid two">
        {data.participants.map((participant) => <article className="panel negotiation-agent" key={participant.participant_id}><div className="approval-head"><div><p className="eyebrow">{participant.role}</p><h2>{participant.agent_id}</h2></div><StatusPill status="AUTHORIZED" /></div><KeyValue label="Principal" value={participant.principal_id} /><KeyValue label="Mandate" value={short(participant.mandate_commitment)} title={participant.mandate_commitment} /><KeyValue label="Private terms" value="HIDDEN LOCALLY" /><KeyValue label="Bounded offer" value="80 BTC · 30,000 USDT" /></article>)}
      </section>

      <section className="panel negotiation-flow" aria-label="Negotiation lifecycle"><ol>{FLOW.map((step, index) => <li key={step}><span>{index + 1}</span><strong>{step}</strong><small>{index < 5 || data.settlement ? "COMPLETE" : "PENDING"}</small></li>)}</ol></section>

      <section className="panel negotiation-agreement"><SectionTitle title="Co-signed Agreement Artifact" note="Both agents accepted the same terms digest" />
        <div className="mode-grid"><KeyValue label="Agreed quantity" value={`${data.agreement?.agreed_quantity || "—"} BTC`} /><KeyValue label="Agreed price" value={`${data.agreement?.agreed_price || "—"} USDT`} /><KeyValue label="Settlement" value={data.settlement?.status || "NOT SETTLED"} /><KeyValue label="Signatures" value={`${data.acceptances.length} / 2 VERIFIED`} /></div>
        <KeyValue label="Terms digest" value={short(data.agreement?.terms_digest)} title={data.agreement?.terms_digest} /><KeyValue label="Artifact digest" value={short(data.agreement?.artifact_digest)} title={data.agreement?.artifact_digest} />
      </section>

      {data.residual && <section className="panel negotiation-residual"><div className="approval-head"><div><p className="eyebrow">RESIDUAL · {data.residual.side} {data.residual.quantity}</p><h2>Residual control returned to Alice Agent</h2></div><StatusPill status={data.residual.status} /></div>
        <p className="negotiation-default">No automatic external execution</p>
        <div className="residual-actions">
          <button disabled={busy || data.residual.version > 0} onClick={() => void residualAction("CONTINUE_NEGOTIATION")}>Continue Negotiation</button>
          <button disabled={busy || data.residual.version > 0} onClick={() => void residualAction("DIRECT_ROUTE_MOCK")}>Route via Mock Adapter</button>
          <button disabled={busy || data.residual.version > 0} onClick={() => void residualAction("DELEGATE_EDGE_EXECUTION_MOCK")}>Delegate to Mock Edge Node</button>
          <button disabled={busy || data.residual.version > 0} onClick={() => void residualAction("CARRY_FORWARD")}>Carry Forward</button>
          <button className="danger" disabled={busy || data.residual.version > 0} onClick={() => void residualAction("CANCEL")}>Cancel</button>
        </div>
        <div className="net-grid"><KeyValue label="Residual owner" value={data.residual.owner_agent_id} /><KeyValue label="Automatic jobs" value={String(data.execution_jobs.filter((job) => job.source !== "EXPLICIT_RESIDUAL_ACTION").length)} /><KeyValue label="Explicit jobs" value={String(data.execution_jobs.filter((job) => job.source === "EXPLICIT_RESIDUAL_ACTION").length)} /><KeyValue label="Agreement 80" value={data.settlement?.status || "UNCHANGED"} /></div>
        {data.execution_jobs.length > 0 && <div className="negotiation-execution-evidence" role="region" aria-label="Residual execution evidence"><KeyValue label="Execution adapter" value={data.execution_jobs.every((job) => job.router_mode === "MOCK") ? "MOCK" : "UNAVAILABLE"} /><KeyValue label="Environment" value="TEST" /><KeyValue label="External job" value={String(data.execution_jobs.length)} /><KeyValue label="Agreement finality" value={data.settlement?.status === "SETTLED" ? "PRESERVED" : "PENDING"} /></div>}
      </section>}

      <section className="panel negotiation-verification" aria-label="Constraint verification"><SectionTitle title="Constraint verification" note="Public verification result" />
        <div className="negotiation-verification-grid">
          {[
            ["Authority constraints", data.proofs.length === 2 && data.proofs.every((proof) => proof.verified) ? "VERIFIED" : "PENDING"],
            ["Private feasibility", data.proofs.length === 2 && data.proofs.every((proof) => proof.verified) ? "VERIFIED" : "PENDING"],
            ["Terms binding", data.proofs.length === 2 && data.proofs.every((proof) => proof.verified) ? "VERIFIED" : "PENDING"],
            ["Freshness and nonce", data.proofs.length === 2 && data.proofs.every((proof) => proof.verified) ? "VERIFIED" : "PENDING"],
            ["Agreement signatures", `${data.acceptances.length}/2 VERIFIED`],
          ].map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}
        </div>
      </section>

      <details className="panel negotiation-proof-details">
        <summary>View proof details</summary>
        <div className="negotiation-proof-copy">
          <KeyValue label="Proof provider" value="Deterministic fixture" />
          <KeyValue label="Verification interface" value="NegotiationProofProvider" />
          <KeyValue label="Public bindings" value="session, commitment, terms digest, nonce, deadline" />
          <KeyValue label="Private mandate fields" value="not received by the operator interface" />
          <KeyValue label="Production ZK negotiation circuit" value="planned protocol milestone" />
          <div className="negotiation-truth-fields" aria-label="Machine-readable proof truth fields">
            <code>proof_mode={data.privacy_boundary.proof_mode}</code>
            <code>zk_status={data.privacy_boundary.zk_status}</code>
            <code>real_zk_negotiation={String(data.privacy_boundary.real_zk_negotiation)}</code>
          </div>
          <p>CipherMesh separates the negotiation-proof interface from the underlying proof implementation. The current acceptance profile uses deterministic proof fixtures, while the protocol schema preserves the commitments, public inputs, and verification boundaries required by a future zero-knowledge negotiation circuit.</p>
        </div>
      </details>
      <p className="redaction">Not collected or displayed: complete mandates, private prices, budgets, inventory, strategy parameters, Chain-of-Thought, and private keys.</p>
    </>}</StateView>
  </main>;
}

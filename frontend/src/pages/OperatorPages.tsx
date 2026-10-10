import { useEffect, useRef, useState } from "react";
import { ApiError, api, type CoordinationIntent, type CoordinationView, type PrivacyDisclosure as PrivacyDisclosureData } from "../api";
import { useLoad, useTaskPolling } from "../hooks";
import { navigate } from "../app/router";
import { SettlementOverview } from "../private-settlement/components/SettlementOverview";
import { KeyValue, Metric, SectionTitle, StateView, StatusPill } from "../shared/components";
import { ResearchCapabilities } from "./ResearchCapabilities";
import {
  approvalTiming,
  formatExpiry,
  formatQuantity,
  formatRatioAsPercent,
  orderedEvents,
  sanitiseForDisplay,
  validateDeterministicSeed,
} from "../shared/formatters";

function recordingTaskIdempotencyKey(generationId: string): string {
  const storageKey = `ciphermesh-recording-task:${generationId}`;
  try {
    const existing = window.sessionStorage.getItem(storageKey);
    if (existing) return existing;
    const randomPart = typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const created = `recording-task-${randomPart}`;
    window.sessionStorage.setItem(storageKey, created);
    return created;
  } catch {
    return `recording-task-${generationId}`;
  }
}

export function Overview() {
  const state = useLoad(api.overview, []);
  const data = state.data;
  const [taskPhase, setTaskPhase] = useState<"IDLE" | "CREATING" | "RUNNING">("IDLE");
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const taskBusy = useRef(false);
  const taskIdempotencyKey = useRef<string | null>(null);

  const createTask = async () => {
    if (taskBusy.current) return;
    const generationId = data?.operational.recording_generation_id;
    if (!generationId) return;
    taskBusy.current = true;
    taskIdempotencyKey.current ||= recordingTaskIdempotencyKey(generationId);
    setActionError(null);
    setTaskPhase("CREATING");
    queueMicrotask(() => setTaskPhase("RUNNING"));
    try {
      const task = await api.createRecordingTask(taskIdempotencyKey.current);
      navigate(`/tasks/${task.task_id}`);
    } catch (value) {
      setActionError(value as ApiError);
      setTaskPhase("IDLE");
      taskBusy.current = false;
    }
  };

  const openNegotiation = () => navigate("/private-negotiation");

  return (
    <main>
      <header className="page-header">
        <div><p className="eyebrow">CONTROL PLANE</p><h1>System overview</h1></div>
        <div className="header-actions">
          <button className="secondary" disabled={taskPhase !== "IDLE" || !data?.operational.recording_generation_id} onClick={() => void createTask()}>{taskPhase === "IDLE" ? "Create task" : taskPhase}</button>
          <button onClick={openNegotiation}>Create private negotiation</button>
        </div>
      </header>
      <SettlementOverview />
      <StateView loading={state.loading} error={state.error}>
        {data && <>
          <div className="simulation-banner operational-banner">SYSTEM CONNECTED · BACKEND-AUTHORITATIVE · AUDIT TRAIL ENABLED</div>
          {actionError && <p className="form-error panel">{actionError.code}: {actionError.message}</p>}
          <section className="mode-grid">
            <Metric label="Agent runtime" value={data.operational.runtime_status} />
            <Metric label="Private negotiation" value={data.operational.negotiation_status.replaceAll("_", " ")} />
            <Metric label="Verification" value={data.operational.verification_status} accent="violet" />
            <Metric label="Pending approvals" value={String(data.operational.pending_approval_count)} accent="orange" />
          </section>
          <details className="panel environment-details">
            <summary>Environment details</summary>
            <div className="net-grid">
              <KeyValue label="Profile" value={data.operational.profile} />
              <KeyValue label="Research provider" value={data.operational.research_provider} />
              <KeyValue label="Proof provider" value={data.operational.proof_provider} />
              <KeyValue label="Router provider" value={data.operational.router_provider} />
              <KeyValue label="Chain ID" value={String(data.operational.chain_id)} />
              <KeyValue label="Deployment" value={data.operational.testnet_deployment_status} />
              <KeyValue label="Database revision" value={data.operational.database_revision || "UNAVAILABLE"} />
              <KeyValue label="Recording generation" value={data.operational.recording_generation_id || "NOT INITIALIZED"} title={data.operational.recording_generation_id || undefined} />
            </div>
          </details>
          <ResearchCapabilities />
          <section className="grid two">
            <div className="panel">
              <SectionTitle title="Component readiness" note="Sanitised backend checks" />
              <div className="component-list">
                {Object.entries(data.components).map(([name, item]) => (
                  <div className="component" key={name}>
                    <span>{name.replaceAll("_", " ")}</span>
                    <StatusPill status={item.status} />
                  </div>
                ))}
              </div>
            </div>
            <div className="panel">
              <SectionTitle title="Benchmark snapshot" note={`${data.evaluation.sample_count || 0} offline paired runs`} />
              {data.evaluation.available ? data.evaluation.baselines.map((row) => (
                <div className="benchmark-row" key={row.baseline}>
                  <strong>{row.baseline}</strong>
                  <span>{(row.task_success_rate * 100).toFixed(0)}% success</span>
                  <span>{row.mean_steps.toFixed(1)} steps</span>
                </div>
              )) : <p className="muted">No machine results available.</p>}
            </div>
          </section>
          <section className="panel">
            <SectionTitle title="Recent tasks" note="Source: persistent Agent Runtime" />
            <TaskTable tasks={data.recent_tasks} />
          </section>
        </>}
      </StateView>
    </main>
  );
}

function TaskTable({ tasks }: { tasks: Array<any> }) {
  if (!tasks.length) return <p className="muted">No tasks in this isolated database.</p>;
  return (
    <div className="table-wrap"><table><thead><tr><th>Task</th><th>Status</th><th>Steps</th><th>Tools</th><th>Replans</th></tr></thead>
      <tbody>{tasks.map((task) => <tr key={task.task_id} onClick={() => navigate(`/tasks/${task.task_id}`)}>
        <td><code>{task.task_id.slice(0, 12)}</code></td><td><StatusPill status={task.status} /></td>
        <td>{task.used_steps}/{task.max_steps}</td><td>{task.used_tool_calls}/{task.max_tool_calls}</td>
        <td>{task.used_replans}/{task.max_replans}</td>
      </tr>)}</tbody></table></div>
  );
}

export function CreateTask() {
  const [scenario, setScenario] = useState("BUY");
  const [seedInput, setSeedInput] = useState("17");
  const [riskCap, setRiskCap] = useState(0.1);
  const [fault, setFault] = useState("none");
  const [error, setError] = useState<ApiError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const seed = validateDeterministicSeed(seedInput);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!seed.valid) return;
    setSubmitting(true);
    try {
      const task = await api.createTask({
        symbol: "BTC/USDT", scenario, risk_cap: riskCap, execute: true,
        force_conflict: fault === "conflict",
        force_low_research: fault === "research-insufficient",
        max_steps: 32, tool_budget: 20, token_budget: 0, max_replans: 3,
        deterministic_seed: seed.value,
      });
      navigate(`/tasks/${task.task_id}`);
    } catch (value) {
      setError(value as ApiError);
    } finally {
      setSubmitting(false);
    }
  };
  return <main><header className="page-header"><div><p className="eyebrow">SIMULATED INPUT</p><h1>Create task</h1></div></header>
    <div className="simulation-banner">No private keys, wallets, real Router, or real funds are accepted.</div>
    <form className="panel form-grid" onSubmit={submit}>
      <label>Symbol<input value="BTC/USDT" disabled /></label>
      <label>Market fixture<select value={scenario} onChange={(e) => setScenario(e.target.value)}>
        <option>BUY</option><option>SELL</option><option>HOLD</option>
      </select></label>
      <label>Corpus fixture<input value="Offline reviewed corpus" disabled /></label>
      <label>Risk cap<input type="number" min="0" max="1" step="0.01" value={riskCap} onChange={(e) => setRiskCap(Number(e.target.value))} /></label>
      <label>Deterministic seed
        <input
          type="number"
          min="0"
          max="2147483647"
          step="1"
          inputMode="numeric"
          value={seedInput}
          aria-invalid={!seed.valid}
          aria-describedby="deterministic-seed-help deterministic-seed-error"
          onChange={(event) => setSeedInput(event.target.value)}
        />
        <span className="field-help" id="deterministic-seed-help">
          Controls deterministic demo randomness. It is not used for cryptographic keys or nonces.
        </span>
        {!seed.valid && <span className="field-error" id="deterministic-seed-error" role="alert">{seed.error}</span>}
      </label>
      <label>Demo fault<select value={fault} onChange={(e) => setFault(e.target.value)}>
        <option value="none">None</option><option value="conflict">Research / Quant conflict</option>
        <option value="research-insufficient">Insufficient research</option>
      </select></label>
      {error && <div className="form-error">{error.code}: {error.message}</div>}
      <button disabled={submitting || !seed.valid}>{submitting ? "Creating…" : "Create isolated task"}</button>
    </form>
  </main>;
}

export function TaskDetail({ taskId }: { taskId: string }) {
  const state = useTaskPolling(() => api.taskDetail(taskId), [taskId]);
  const data = state.data;
  useEffect(() => {
    // Route identity, rather than polling data, owns page-position resets.
    window.scrollTo({ top: 0, left: 0, behavior: "auto" });
  }, [taskId]);
  return <main data-testid="task-detail-root"><header className="page-header"><div><p className="eyebrow">TRACE {taskId.slice(0, 12)}</p><h1>Task detail</h1></div>
    {data?.task.status === "WAITING_APPROVAL" && <button className="warning" onClick={() => navigate(`/tasks/${taskId}/approval`)}>Review approval</button>}
  </header><StateView loading={state.loading} error={state.error}>{data && <>
    <section className="mode-grid">
      <Metric label="State" value={data.task.status} accent={data.task.status === "WAITING_APPROVAL" ? "orange" : "cyan"} />
      <Metric label="Current node" value={data.task.current_node} />
      <Metric label="Signal / Risk" value={`${data.task.signal || "—"} / ${data.task.risk_decision || "—"}`} />
      <Metric label="Steps / replans" value={`${data.task.steps} / ${data.task.replans}`} />
      <Metric label="Deterministic seed" value={String(data.task.deterministic_seed)} />
    </section>
    <section className="grid two"><div className="panel"><SectionTitle title="Agent artifacts" note="Digests and structured summaries only" />
      {Object.entries(data.artifact_summaries).map(([type, payload]) => <ArtifactDisclosure key={type} type={type} payload={payload} />)}
    </div><div className="panel"><SectionTitle title="Execution lifecycle" note="Mock Router / simulated funds" />
      <KeyValue label="Proof" value={data.task.proof_receipt_ref ? `verified · ${data.task.proof_receipt_ref.slice(0, 12)}` : "not generated"} />
      <KeyValue label="Settlement" value={data.task.settlement_id || "none"} />
      <KeyValue label="Execution jobs" value={String(data.lifecycle.execution_jobs.length)} />
      <KeyValue label="Receipts" value={String(data.task.final_receipt_ids.length)} />
    </div></section>
    <section className="panel"><SectionTitle title="Event timeline" note="Sequence-deduplicated backend events" />
      <div className="timeline">{orderedEvents(data.events).map((event) => <div className="event" key={event.sequence}><span>{event.sequence}</span><div><strong>{event.event_type}</strong><small>{event.node_name || event.reason_code || "state transition"}</small></div></div>)}</div>
    </section>
    <p className="redaction">Not displayed: {data.redactions.join(", ")}.</p>
  </>}</StateView></main>;
}

function ArtifactDisclosure({ type, payload }: { type: string; payload: unknown }) {
  const [expanded, setExpanded] = useState(false);
  return <div className="artifact-disclosure">
    <button
      className="artifact-toggle"
      type="button"
      aria-expanded={expanded}
      onClick={() => setExpanded((current) => !current)}
    >{type}</button>
    {expanded && <pre>{JSON.stringify(sanitiseForDisplay(payload), null, 2)}</pre>}
  </div>;
}

function useApprovalClock(expiresAt: string | undefined) {
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    const initial = Date.now();
    setNowMs(initial);
    if (approvalTiming(expiresAt, initial).expired) return undefined;
    const timer = window.setInterval(() => {
      const current = Date.now();
      setNowMs(current);
      if (approvalTiming(expiresAt, current).expired) {
        window.clearInterval(timer);
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [expiresAt]);
  return approvalTiming(expiresAt, nowMs);
}

export function Approval({ taskId }: { taskId: string }) {
  const state = useTaskPolling(() => api.taskDetail(taskId), [taskId]);
  const [message, setMessage] = useState("");
  const resolve = async (decision: "APPROVED" | "REJECTED") => {
    if (!state.data?.approval) return;
    try {
      await api.approve(taskId, {
        approval_request_id: state.data.approval.approval_request_id,
        expected_version: state.data.approval.version,
        decision,
        reason_code: `UI_${decision}`,
      });
      navigate(`/tasks/${taskId}`);
    } catch (value) {
      const error = value as ApiError;
      setMessage(error.status === 409 ? "Approval changed or expired. Refresh required." : error.message);
      await state.reload();
    }
  };
  const approval = state.data?.approval;
  const intent = state.data?.artifact_summaries["intent.proposed"];
  const timing = useApprovalClock(approval?.expires_at);
  const pendingExpired = approval?.status === "EXPIRED"
    || (approval?.status === "PENDING" && timing.expired);
  const approvedWindowClosed = approval?.status === "APPROVED" && timing.expired;
  const displayStatus = approval?.status === "PENDING" && pendingExpired
    ? "EXPIRED"
    : approval?.status;
  const remaining = approval?.status === "PENDING"
    ? (pendingExpired ? "Expired" : `Expires in ${timing.remaining}`)
    : timing.expired ? "Authorization window closed" : "Finalized";
  const quantity = formatQuantity(
    intent?.quantity,
    String(intent?.symbol || state.data?.task.symbol || ""),
  );
  const signed = approval?.signature_mode === "EIP712_V1";
  const shortHex = (value: string | null | undefined) => value
    ? `${value.slice(0, 14)}…${value.slice(-8)}`
    : "—";
  return <main><header className="page-header"><div><p className="eyebrow">HUMAN SAFETY GATE</p><h1>Approval review</h1></div></header>
    {signed && <div className="simulation-banner">LOCAL DEMO SIGNER · SIMULATED FUNDS · MOCK ROUTER · NOT PRIVATE MATCHING · NO PRODUCTION KEY CUSTODY</div>}
    <StateView loading={state.loading} error={state.error}>{state.data && approval ? <div className="panel approval-card">
      <div className="approval-head"><StatusPill status={displayStatus || "EXPIRED"} /><code>v{approval.version} · {approval.approval_digest_short}</code></div>
      <div className="approval-grid">
        <KeyValue label="Side" value={String(intent?.side || "—")} /><KeyValue label="Quantity" value={`${quantity.display} ${quantity.unit}`} title={`Exact quantity: ${quantity.exact} ${quantity.unit}`} />
        <KeyValue label="Symbol" value={String(intent?.symbol || state.data.task.symbol)} /><KeyValue label="Max slippage" value={`${intent?.max_slippage_bps || "—"} bps`} />
        <KeyValue label="Signal" value={state.data.task.signal || "—"} /><KeyValue label="Risk" value={state.data.task.risk_decision || "—"} />
        <KeyValue label="Constraint" value={state.data.constraint?.constraint_digest_short || "—"} /><KeyValue label="Expiry" value={formatExpiry(approval.expires_at)} />
        <KeyValue label="Remaining" value={remaining} />
        <KeyValue label="Signature mode" value={approval.signature_mode} />
        {signed && <>
          <KeyValue label="Commitment version" value={`Canonical Intent v${approval.canonical_intent_version || "?"}`} />
          <KeyValue label="Intent commitment" value={shortHex(approval.intent_commitment)} title={approval.intent_commitment || undefined} />
          <KeyValue label="Expected signer" value={shortHex(approval.expected_signer_address)} title={approval.expected_signer_address || undefined} />
          <KeyValue label="Key version" value={String(approval.expected_key_version || "—")} />
          <KeyValue label="EIP-712 domain" value={`${approval.signature_domain?.environment || "—"} · chain ${approval.signature_domain?.chainId || "—"}`} />
          <KeyValue label="Authorization nonce" value={approval.authorization_nonce_short ? `${approval.authorization_nonce_short}…` : "—"} />
          <KeyValue label="Signature deadline" value={approval.signature_deadline ? formatExpiry(approval.signature_deadline) : "—"} />
          <KeyValue label="Signature status" value={approval.signature_status} />
          <KeyValue label="Verified signer" value={shortHex(approval.verified_signer_address)} title={approval.verified_signer_address || undefined} />
          <KeyValue label="Nonce status" value={approval.nonce_status} />
        </>}
      </div>
      {signed && approval.signature_status === "VERIFIED" && <div className="crypto-verification"><strong>INTENT COMMITTED</strong><strong>EIP-712 SIGNATURE VERIFIED</strong><strong>AUTHORIZED NONCE CONSUMED</strong></div>}
      {signed && approval.signature_status !== "VERIFIED" && <p className="signer-notice" role="status">This request requires the isolated LOCAL DEMO SIGNER CLI. The browser does not hold or use a private key.</p>}
      {pendingExpired && <p className="expiry-notice" role="alert">This approval request has expired. Create a new task or request a new approval.</p>}
      {approvedWindowClosed && <p className="history-notice" role="status">Approval finalized. The authorization window has now closed.<br />Any new execution must pass current backend revalidation.</p>}
      {approval.status === "REJECTED" && <p className="history-notice" role="status">This approval was rejected and is retained as an audit record.</p>}
      {message && <p className="form-error">{message}</p>}
      <div className="approval-actions"><button className="danger" disabled={signed || pendingExpired || approval.status !== "PENDING"} onClick={() => void resolve("REJECTED")}>Reject</button>
      <button disabled={signed || pendingExpired || approval.status !== "PENDING"} onClick={() => void resolve("APPROVED")}>{signed ? "Sign with local CLI" : "Approve exact plan"}</button></div>
    </div> : <div className="panel muted">No pending approval for this task.</div>}</StateView>
  </main>;
}

export function Evaluation() {
  const state = useLoad(api.evaluation, []);
  return <main><header className="page-header"><div><p className="eyebrow">PHASE SIX · OFFLINE</p><h1>Architecture evaluation</h1></div></header>
    <StateView loading={state.loading} error={state.error}>{state.data && <>
      <div className="simulation-banner">SIMULATED DATA · N={state.data.sample_count || 0} · REPORTED TOKENS UNAVAILABLE</div>
      <section className="panel"><div className="comparison">
        {state.data.baselines.map((row) => <div className="baseline-card" key={row.baseline}><h2>{row.baseline}</h2>
          <Metric label="Task success" value={`${(row.task_success_rate * 100).toFixed(1)}%`} />
          <KeyValue label="Fault recovery" value={`${(row.fault_recovery_rate * 100).toFixed(1)}%`} />
          <KeyValue label="Mean steps" value={row.mean_steps.toFixed(1)} />
          <KeyValue label="Mean latency" value={`${row.mean_latency_ms.toFixed(1)} ms`} />
          <KeyValue label="Estimated tokens" value={row.mean_estimated_tokens.toFixed(0)} />
          <KeyValue label="Critical violations" value={String(row.critical_safety_violations)} />
        </div>)}
      </div></section><p className="redaction">{state.data.notice} No real return or prediction claim is made.</p>
    </>}</StateView></main>;
}

export function ZKProof() {
  const state = useLoad(api.zk, []);
  const data = state.data;
  const stability = data?.stability_result as any;
  return <main><header className="page-header"><div><p className="eyebrow">EXPERIMENTAL VERIFICATION BOUNDARY</p><h1>Proof &amp; trust</h1><p className="muted">CipherMesh uses four distinct verification layers. Each layer makes a narrower claim and must not be presented as if the settlement contract directly verified the EZKL proof.</p></div></header>
    <section className="private-settlement-warning"><strong>Research/testnet prototype</strong><span>Current artifact check mode: UNSAFE · offchain EZKL verification · trusted verifier service · contract does not verify EZKL directly.</span></section>
    <section className="grid two proof-trust-layers" aria-label="Private settlement verification layers">
      <article className="panel"><p className="eyebrow">LAYER 1</p><h2>EZKL proof</h2><p>Proves the Bollinger circuit computation over its public price inputs and public outputs, including the decoded signal.</p><p className="muted">It does not prove the intent ID, wallet, direction, quantity, limit price, token pair, batch or settlement.</p></article>
      <article className="panel"><p className="eyebrow">LAYER 2</p><h2>Application intent check</h2><p>The trusted verifier service recovers the IntentV2 wallet signature and checks signal/side policy, allowed tokens, integer quantity and price, nonce, deadline, artifact and configured policy.</p><p className="muted">These are application checks. They are not constraints proved by the EZKL circuit.</p></article>
      <article className="panel"><p className="eyebrow">LAYER 3</p><h2>BatchPermit</h2><p>The verifier service signs the final batch hash, proof evidence root, intent check root, policy hash, verifier epoch and expiry.</p><p className="muted">The permit attests that the service completed its offchain checks. Compromise of that service remains a trust risk.</p></article>
      <article className="panel"><p className="eyebrow">LAYER 4</p><h2>Settlement contract</h2><p>Checks the EIP-712 domain, intent and allocation signatures, BatchPermit signer and epoch, nonces, replay protection, batch roots, limits, payment caps, minimum receipts, conservation, allowance, balance, atomic transfers and reentrancy protection.</p><p className="muted">The settlement contract does not verify the EZKL proof directly.</p></article>
    </section>
    <StateView loading={state.loading} error={state.error}>{data && <>
      <div className="section-title"><h2>Research provider telemetry</h2><span>Existing proof-provider measurements; separate from V2 contract verification</span></div>
      <section className="mode-grid"><Metric label="Provider" value={String(data.provider).toUpperCase()} accent="violet" />
        <Metric label="Circuit" value={String(data.circuit_version)} accent="violet" /><Metric label="Model" value={String(data.model_version)} />
        <Metric label="Continuous verify" value={stability ? `${stability.prove_seconds.count}/${stability.prove_seconds.count}` : "unavailable"} />
      </section>
      <section className="grid two"><div className="panel"><SectionTitle title="Measured stability" note="Machine-generated Phase 7 result" />
        <KeyValue label="Setup" value={stability ? `${stability.setup_seconds.toFixed(2)} s` : "unavailable"} />
        <KeyValue label="Prove p50 / p95" value={stability ? `${stability.prove_seconds.p50.toFixed(2)} / ${stability.prove_seconds.p95.toFixed(2)} s` : "unavailable"} />
        <KeyValue label="Verify p50 / p95" value={stability ? `${stability.verify_seconds.p50.toFixed(2)} / ${stability.verify_seconds.p95.toFixed(2)} s` : "unavailable"} />
        <KeyValue label="Proof size" value={stability ? `≈${Math.round(stability.proof_sizes[0] / 1024)} KiB` : "unavailable"} />
      </div><div className="panel boundary"><SectionTitle title="Additional non-claims" note="Non-negotiable disclosure" />
        <p>Current circuit inputs and outputs are public.</p>
        <p>Poseidon Witness commitment is application-layer binding and is not constrained inside the current circuit.</p>
        <p>The proof does not prove LLM correctness, Agent correctness, profitability, or market safety.</p>
      </div></section>
    </>}</StateView></main>;
}

function GrossIntentCard({
  item,
  onResolve,
  busy,
}: {
  item: CoordinationIntent;
  onResolve: (item: CoordinationIntent, decision: "APPROVED" | "REJECTED") => void;
  busy: boolean;
}) {
  const pending = item.approval_status === "PENDING";
  const signed = item.signature_mode === "EIP712_V1";
  return <article className={`intent-card intent-${item.side.toLowerCase()}`}>
    <div className="approval-head"><div><p className="eyebrow">{item.agent}</p><h2>{item.side} {item.quantity} {item.asset.split("/")[0]}</h2></div><StatusPill status={item.approval_status} /></div>
    <KeyValue label="Limit price" value={`${item.limit_price} ${item.asset.split("/")[1]}`} />
    <KeyValue label="Approver" value={item.required_approver} />
    <KeyValue label="Proof" value={`${item.proof_status}${item.proof_provider ? ` · ${item.proof_provider}` : ""}`} />
    <KeyValue label="Intent" value={item.intent_id ? item.intent_id.slice(0, 14) : "pending approval"} title={item.intent_id} />
    <KeyValue label="Expiry" value={item.approval_expiry ? formatExpiry(item.approval_expiry) : "unavailable"} />
    <KeyValue label="Signature" value={`${item.signature_mode} · ${item.signature_status}`} />
    {signed && <><KeyValue label="Intent commitment" value={item.intent_commitment ? `${item.intent_commitment.slice(0, 14)}…` : "pending"} title={item.intent_commitment || undefined} />
      <KeyValue label="Expected signer" value={item.expected_signer_address ? `${item.expected_signer_address.slice(0, 12)}…` : "unavailable"} title={item.expected_signer_address || undefined} />
      <KeyValue label="Verified signer" value={item.verified_signer_address ? `${item.verified_signer_address.slice(0, 12)}…` : "pending"} title={item.verified_signer_address || undefined} />
      <KeyValue label="Nonce" value={`${item.authorization_nonce_short || "unavailable"} · ${item.nonce_status}`} /></>}
    <div className="approval-actions compact">
      <button className="danger" disabled={signed || !pending || busy} onClick={() => onResolve(item, "REJECTED")}>Reject</button>
      <button disabled={signed || !pending || busy} onClick={() => onResolve(item, "APPROVED")}>{signed ? "Use LOCAL DEMO SIGNER CLI" : `Approve as ${item.required_approver}`}</button>
    </div>
  </article>;
}

export function Netting({ batchId }: { batchId?: string }) {
  const state = useLoad<CoordinationView | null>(
    () => batchId ? api.coordination(batchId) : Promise.resolve(null),
    [batchId],
  );
  useEffect(() => {
    if (!batchId || !state.data || ["EXECUTED", "SETTLED", "REJECTED", "EXPIRED"].includes(state.data.status)) return undefined;
    const timer = window.setInterval(() => void state.reload({ background: true }), 2000);
    return () => window.clearInterval(timer);
  }, [batchId, state.data?.status, state.reload]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const create = async () => {
    setBusy(true); setMessage("");
    try {
      const created = await api.createNettingDemo(17);
      navigate(`/netting/${created.batch_id}`);
    } catch (value) { setMessage((value as ApiError).message); }
    finally { setBusy(false); }
  };
  const resolve = async (item: CoordinationIntent, decision: "APPROVED" | "REJECTED") => {
    setBusy(true); setMessage("");
    try {
      await api.approve(item.task_id, {
        approval_request_id: item.approval_request_id,
        expected_version: item.approval_version,
        decision,
        reason_code: `INNOVATEX_${decision}`,
      }, item.required_approver);
      await state.reload();
    } catch (value) {
      const error = value as ApiError;
      setMessage(`${error.code}: ${error.message}`);
      await state.reload();
    } finally { setBusy(false); }
  };
  const settle = async () => {
    if (!batchId) return;
    setBusy(true); setMessage("");
    try { await api.settleCoordination(batchId); await state.reload(); }
    catch (value) { const error = value as ApiError; setMessage(`${error.code}: ${error.message}`); }
    finally { setBusy(false); }
  };
  if (!batchId) return <main><header className="page-header"><div><p className="eyebrow">LEGACY / COMPATIBILITY PATH</p><h1>Dual-Agent netting demo</h1></div></header>
    <div className="simulation-banner">SIMULATION ONLY · FIXTURE PROOF · MOCK ROUTER · NO REAL FUNDS</div>
    <section className="panel demo-start"><h2>100 BUY + 80 SELL → internal match 80 → external residual BUY 20</h2><p>Creates two independent tasks and two resource-bound approval requests. Matching does not begin until both authorised approvers act.</p>
      {message && <p className="form-error">{message}</p>}<button disabled={busy} onClick={() => void create()}>{busy ? "Creating…" : "Create deterministic demo"}</button></section>
  </main>;
  const data = state.data;
  const net = data?.net_exposure;
  const nettingReduction = formatRatioAsPercent(net?.netting_reduction_ratio);
  const testnet = data?.testnet_settlement;
  return <main><header className="page-header"><div><p className="eyebrow">SHARED CORRELATION {batchId.slice(0, 12)}</p><h1>Batch & netting</h1></div>
    {data?.status === "READY_TO_SETTLE" && <button disabled={busy} onClick={() => void settle()}>Run shared batch</button>}</header>
    <div className="simulation-banner">SIMULATION ONLY · BACKEND-AUTHORITATIVE DECIMAL RESULTS · MOCK ROUTER</div>
    <StateView loading={state.loading} error={state.error}>{data && <>
      <section className="netting-hero panel"><span>In plain language</span><strong>{net ? `${net.gross_buy} BUY and ${net.gross_sell} SELL matched ${net.internal_matched_quantity} internally. Only ${net.external_execution_quantity} ${net.net_side || ""} goes to mock execution.` : "Approve both independent intents, then run one shared batch."}</strong><StatusPill status={data.status} /></section>
      {message && <p className="form-error panel">{message}</p>}
      <section className="grid two">{data.gross_intents.map((item) => <GrossIntentCard key={item.task_id} item={item} onResolve={(target, decision) => void resolve(target, decision)} busy={busy} />)}</section>
      <section className="panel"><SectionTitle title="Internal match" note="One shared BatchAuction settlement" />
        {data.internal_match ? <div className="mode-grid"><Metric label="Matched" value={`${data.internal_match.matched_quantity} BTC`} /><Metric label="Buyer / seller" value={`${data.internal_match.buyer} / ${data.internal_match.seller}`} /><Metric label="Match price" value={`${data.internal_match.match_price} USDT`} /><Metric label="Rule" value={data.internal_match.pricing_source} /></div> : <p className="muted">No internal match has been created.</p>}
      </section>
      <section className="panel"><SectionTitle title="Net exposure" note="Exact values supplied by backend" />
        {net ? <div className="net-grid"><KeyValue label="Gross buy" value={net.gross_buy} /><KeyValue label="Gross sell" value={net.gross_sell} /><KeyValue label="Internal match" value={net.internal_matched_quantity} /><KeyValue label="Residual buy" value={net.residual_buy} /><KeyValue label="Residual sell" value={net.residual_sell} /><KeyValue label="External execution" value={`${net.external_execution_quantity} ${net.net_side || ""}`} /><KeyValue label="External quantity avoided" value={net.externally_avoided_quantity} /><div className="netting-highlight"><KeyValue label="External flow reduction" value={nettingReduction} title={nettingReduction === "—" ? undefined : `Backend ratio: ${net.netting_reduction_ratio}`} /></div></div> : <p className="muted">Available after shared settlement.</p>}
      </section>
      <section className="panel testnet-proof-panel" aria-label="Sepolia testnet proof">
        <SectionTitle title="Ethereum Sepolia · Test assets only" note="Internal DvP evidence, never residual routing" />
        <div className="simulation-banner testnet-warning">Testnet demo — no real asset value. The 20-unit residual is not a live DEX fill.</div>
        <div className="net-grid">
          <KeyValue label="Allocation" value={`${net?.internal_matched_quantity || "—"} internal / ${net?.external_execution_quantity || "—"} residual`} />
          <KeyValue label="Internal execution" value={testnet?.internal_onchain_status || "NOT_SUBMITTED"} />
          <KeyValue label="Residual execution" value="Mock / Not externally routed" />
          <KeyValue label="Network" value="Ethereum Sepolia (11155111)" />
          <KeyValue label="Contract" value={testnet ? `${testnet.contract_address.slice(0, 12)}…` : "Not configured"} title={testnet?.contract_address} />
          <KeyValue label="Plan digest" value={testnet ? `${testnet.plan_digest.slice(0, 14)}…` : "Not prepared"} title={testnet?.plan_digest} />
          <KeyValue label="Block / time" value={testnet?.receipt ? `${testnet.receipt.block_number} / ${new Date(testnet.receipt.block_timestamp * 1000).toLocaleString("en-SG", { timeZone: "Asia/Singapore", timeZoneName: "short" })}` : "Awaiting confirmed receipt"} />
          <KeyValue label="Reconciliation" value={testnet?.receipt?.reconciled ? "EVENT + BALANCES VERIFIED" : "NOT CONFIRMED"} />
        </div>
        {testnet?.tx_hash && <a href={`https://sepolia.etherscan.io/tx/${testnet.tx_hash}`} target="_blank" rel="noreferrer">View testnet transaction {testnet.tx_hash.slice(0, 14)}…</a>}
      </section>
      <section className="grid two"><div className="panel"><SectionTitle title="Residual execution" note="Mock Router only" />{data.execution_jobs.length ? data.execution_jobs.map((job) => <div key={job.execution_job_id}><KeyValue label="Job" value={job.execution_job_id.slice(0, 14)} title={job.execution_job_id} /><KeyValue label="Residual" value={`${job.quantity} ${job.side}`} /><KeyValue label="Status" value={job.status} /></div>) : <p className="muted">No external execution job.</p>}</div>
        <div className="panel"><SectionTitle title="End-to-end audit" note={`${data.audit_events.length} correlated events`} /><div className="timeline compact-timeline">{orderedEvents(data.audit_events).slice(-12).map((event) => <div className="event" key={`${event.task_id}-${event.sequence}`}><span>{event.sequence}</span><div><strong>{event.event_type}</strong><small>{event.reason_code || event.task_id?.slice(0, 10)}</small></div></div>)}</div></div></section>
    </>}</StateView>
  </main>;
}

type PrivacyRow = PrivacyDisclosureData["rows"][number];

const PRIVACY_GROUPS = [
  { label: "Identity & strategy", fields: ["Agent identity", "Strategy rationale", "Full portfolio position", "Risk limit"] },
  { label: "Intent terms", fields: ["Asset", "Side", "Quantity", "Price constraint"] },
  { label: "Governance evidence", fields: ["Approval decision", "Proof receipt", "Audit metadata"] },
  { label: "Coordination outcome", fields: ["Match result", "Net exposure", "Execution receipt"] },
] as const;

const PRIVACY_ROLE_LABELS: Record<string, string> = {
  "Originating Agent": "Originator",
  "Counterparty Agent": "Counterparty",
  "Matcher/Coordinator": "Matcher",
  "Human Approver": "Approver",
  "Execution Adapter": "Execution",
  Auditor: "Auditor",
};

const PRIVACY_LEGEND = ["Private", "Conditional", "Execution", "Audit", "Proven", "Not protected"] as const;

function privacySemantic(state: string) {
  if (state === "Private") return { label: "Private", kind: "private" };
  if (state === "Public to execution layer") return { label: "Execution", kind: "execution" };
  if (state === "Audit-only") return { label: "Audit", kind: "audit" };
  if (state === "Proven") return { label: "Proven", kind: "proven" };
  if (state === "Not currently protected") return { label: "Not protected", kind: "not-protected" };
  return { label: "Conditional", kind: "conditional" };
}

function PrivacyState({ state, role }: { state: string; role?: string }) {
  const semantic = privacySemantic(state);
  const accessible = role ? `${role}: ${state}. Category: ${semantic.label}.` : `${state}. Category: ${semantic.label}.`;
  return <span className="privacy-state-wrap" aria-label={accessible} title={state}>
    <span className={`privacy-state privacy-state-${semantic.kind}`} aria-hidden="true">{semantic.label}</span>
    <small aria-hidden="true">{state}</small>
  </span>;
}

function groupedPrivacyRows(rows: PrivacyRow[]) {
  const byField = new Map(rows.map((row) => [row.field, row]));
  const grouped = PRIVACY_GROUPS.map((group) => ({
    label: group.label,
    rows: group.fields.flatMap((field) => {
      const row = byField.get(field);
      return row ? [row] : [];
    }),
  }));
  const known = new Set<string>(PRIVACY_GROUPS.flatMap((group) => [...group.fields]));
  const other = rows.filter((row) => !known.has(row.field));
  return other.length ? [...grouped, { label: "Other disclosures", rows: other }] : grouped;
}

function privacySecurityInterpretation(row: PrivacyRow) {
  const states = Object.values(row.visibility);
  if (states.includes("Not currently protected")) {
    return "Not protected in the current prototype. Do not treat this field as confidential.";
  }
  if (states.every((value) => value === "Private")) {
    return "Not disclosed across the demo roles. This does not imply additional cryptographic enforcement beyond the stated boundary.";
  }
  return "Visibility is role- and stage-dependent. A commitment or receipt does not by itself provide Policy ZK or private matching.";
}

export function PrivacyDisclosure() {
  const state = useLoad(api.privacyDisclosure, []);
  const data = state.data;
  const [selectedField, setSelectedField] = useState("Agent identity");
  const [expandedFields, setExpandedFields] = useState<Set<string>>(() => new Set(["Agent identity"]));
  const selected = data?.rows.find((row) => row.field === selectedField) ?? data?.rows[0];
  const groups = data ? groupedPrivacyRows(data.rows) : [];
  const selectField = (field: string) => setSelectedField(field);
  const toggleField = (field: string) => {
    setSelectedField(field);
    setExpandedFields((current) => {
      const next = new Set(current);
      if (next.has(field)) next.delete(field); else next.add(field);
      return next;
    });
  };
  return <main className="privacy-page"><header className="page-header privacy-header"><div><p className="eyebrow">PRIVATE NEGOTIATION DISCLOSURE</p><h1>Privacy</h1><p>What remains offchain, what the trusted service receives, and what becomes public during settlement.</p></div></header>
    <section className="privacy-prototype-boundary" aria-labelledby="prototype-boundary-title">
      <p className="eyebrow">CURRENT PRODUCT BOUNDARY</p>
      <h2 id="prototype-boundary-title">Private means controlled pre-match intent disclosure and personal allocation views.</h2>
      <div className="privacy-boundary-flags"><strong>Onchain calldata and transfers are public.</strong><strong>Trusted verifier service.</strong></div>
      <p>The service receives signed intent terms and proof bytes to verify and match them. The system is not fully anonymous and does not hide settlement addresses, calldata, ERC-20 transfers, receipts or events.</p>
    </section>
    <section className="privacy-summary" aria-label="Private settlement disclosure lifecycle">
      <article><p className="eyebrow">INTENT CREATION</p><h2>Wallet authorization</h2><p>IntentV2 signs owner, pair and token addresses, side, integer quantity, limit, caps, nonce, policy and deadline. A signature is not an onchain transaction.</p></article>
      <article><p className="eyebrow">PROOF SUBMISSION</p><h2>Public circuit data</h2><p>Proof bytes reach the local service. Public price inputs and Bollinger outputs are visible. The circuit does not prove intent identity or trade terms.</p></article>
      <article><p className="eyebrow">TRUSTED VERIFIER</p><h2>Separate checks</h2><p>The service verifies EZKL, decodes the signal, checks the wallet signature and policy, then signs a batch-bound permit.</p></article>
      <article><p className="eyebrow">BATCH MATCHING</p><h2>Personal allocation</h2><p>Integer matching occurs offchain. Users see their own complete intent and allocation plus necessary public batch status, not other users' private allocation payloads.</p></article>
      <article><p className="eyebrow">ONCHAIN SETTLEMENT</p><h2>Public execution</h2><p>Settlement calldata, participant addresses, token transfers, transaction receipt and contract events are visible to chain observers.</p></article>
      <article><p className="eyebrow">HISTORY</p><h2>Three data sources</h2><p>SQLite retains lifecycle audit data, sessionStorage retains the resumable batch reference, and confirmed settlement events remain public onchain.</p></article>
    </section>
    <StateView loading={state.loading} error={state.error}>{data && <>
      <section className="privacy-summary" aria-label="Privacy boundary summary">
        <article><p className="eyebrow">LOCAL SERVICE ONLY</p><h2>Deployment boundary</h2><p>The Flask API has no production public authentication and must remain local or access-controlled.</p></article>
        <article><p className="eyebrow">MINIMIZED DISPLAY</p><h2>Counterparty data</h2><p>The batch UI shares signature counts and personal allocations without proactively displaying other users' full intents.</p></article>
        <article><p className="eyebrow">RESEARCH COMPATIBILITY</p><h2>Legacy evidence</h2><p>The matrix below describes retained legacy and research APIs and does not override the current settlement disclosures above.</p></article>
      </section>

      <section className="panel privacy-matrix-section" aria-labelledby="privacy-matrix-title">
        <div className="section-title"><div><h2 id="privacy-matrix-title">Research and compatibility visibility matrix</h2><span>{data.rows.length} fields · {data.roles.length} roles</span></div><span>Backend-reported legacy boundary; select a field for details.</span></div>
        <ul className="privacy-legend" aria-label="Visibility category legend">{PRIVACY_LEGEND.map((label) => {
          const kind = label.toLowerCase().replace(" ", "-");
          return <li key={label}><span className={`privacy-state privacy-state-${kind}`}>{label}</span></li>;
        })}</ul>

        <div className="privacy-desktop-matrix">
          <table className="privacy-matrix">
            <caption className="sr-only">Current field visibility by participant role. Select a field for its full current prototype boundary.</caption>
            <colgroup><col className="privacy-field-column" />{data.roles.map((role) => <col key={role} />)}</colgroup>
            <thead><tr><th scope="col">Field</th>{data.roles.map((role) => <th key={role} scope="col" aria-label={role}>{PRIVACY_ROLE_LABELS[role] ?? role}</th>)}</tr></thead>
            {groups.map((group) => <tbody key={group.label} aria-label={group.label}>
              <tr className="privacy-group-row"><th colSpan={data.roles.length + 1} scope="rowgroup">{group.label}</th></tr>
              {group.rows.map((row) => <tr key={row.field} className={selected?.field === row.field ? "privacy-row-selected" : undefined}>
                <th scope="row"><button type="button" aria-pressed={selected?.field === row.field} onClick={() => selectField(row.field)} onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") { event.preventDefault(); selectField(row.field); }
                }}>{row.field}<small>View boundary</small></button></th>
                {data.roles.map((role) => <td key={role}><PrivacyState state={row.visibility[role]} role={role} /></td>)}
              </tr>)}
            </tbody>)}
          </table>
        </div>

        <div className="privacy-mobile-matrix" aria-label="Mobile field visibility list">
          {groups.map((group) => <section key={group.label}><h3>{group.label}</h3>{group.rows.map((row) => {
            const expanded = expandedFields.has(row.field);
            const panelId = `privacy-mobile-${row.field.toLowerCase().replaceAll(" ", "-")}`;
            return <article key={row.field} className="privacy-field-card">
              <button type="button" aria-expanded={expanded} aria-controls={panelId} onClick={() => toggleField(row.field)}>
                <strong>{row.field}</strong><span>{row.current_boundary}</span><small>{expanded ? "Hide role visibility" : "Expand role visibility"}</small>
              </button>
              <div id={panelId} hidden={!expanded}>{data.roles.map((role) => <div key={role}><strong>{role}</strong><PrivacyState state={row.visibility[role]} role={role} /></div>)}</div>
            </article>;
          })}</section>)}
        </div>
      </section>

      {selected && <section className="panel privacy-boundary-detail" aria-labelledby="boundary-detail-title" aria-live="polite">
        <div className="section-title"><div><p className="eyebrow">BOUNDARY DETAIL</p><h2 id="boundary-detail-title">{selected.field}</h2></div><span>Current implementation, not target state</span></div>
        <dl>
          <div><dt>Selected field</dt><dd>{selected.field}</dd></div>
          <div className="privacy-detail-wide"><dt>Current prototype boundary</dt><dd>{selected.current_boundary}</dd></div>
          <div><dt>Visibility stage</dt><dd>{[...new Set(Object.values(selected.visibility))].join(" · ")}</dd></div>
          <div className="privacy-detail-wide"><dt>Relevant roles</dt><dd className="privacy-role-detail">{data.roles.map((role) => <span key={role}><strong>{role}</strong><PrivacyState state={selected.visibility[role]} role={role} /></span>)}</dd></div>
          <div className="privacy-detail-wide"><dt>Security interpretation</dt><dd>{privacySecurityInterpretation(selected)}</dd></div>
        </dl>
      </section>}

      <section className="panel privacy-implementation-facts"><SectionTitle title="Research implementation facts" note="Machine-readable legacy backend source" />
        {Object.entries(data.implementation_boundary).map(([name, value]) => <KeyValue key={name} label={name.replaceAll("_", " ")} value={value} />)}
      </section>
    </>}</StateView>
  </main>;
}

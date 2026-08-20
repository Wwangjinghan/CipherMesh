import { useState } from "react";
import {
  api,
  type AllocationMode,
  type ArenaAllocationSummary,
  type ArenaAuthorityCard,
  type ExternalCondition,
  type FillPolicy,
  type StrategicArenaData,
} from "./api";
import { useLoad } from "./hooks";

const short = (value: string | null, size = 12) =>
  value ? `${value.slice(0, size)}…${value.slice(-6)}` : "unavailable";

const sellerLabel = (principalId: string) => {
  const fixtureName = principalId.match(/^agent-([a-z])-principal$/i)?.[1];
  return fixtureName ? `Seller ${fixtureName.toUpperCase()}` : principalId;
};

function ArenaStatus({ value }: { value: string }) {
  const safe = value.toLowerCase().replaceAll("_", "-");
  return <span className={`status arena-status status-${safe}`}>{value}</span>;
}

function AuthorityDetails({ card }: { card: ArenaAuthorityCard }) {
  return <>
    <div className="arena-signature-row">
      <span>{card.mandate_signature_verified ? "✓" : "×"} Mandate signature</span>
      <span>{card.intent_signature_verified ? "✓" : "×"} Intent signature</span>
    </div>
    <dl className="arena-dl">
      <div><dt>Principal</dt><dd>{card.principal_id}</dd></div>
      <div><dt>Agent</dt><dd>{card.agent_id}</dd></div>
      <div><dt>Quantity / limit</dt><dd>{card.quantity} BTC / {card.limit_price} USDT</dd></div>
      <div><dt>Reliability</dt><dd>{card.reliability}</dd></div>
      <div><dt>Failure cost / unit</dt><dd>{card.failure_cost_per_unit}</dd></div>
      <div><dt>Fill policy</dt><dd>{card.fill_policy}</dd></div>
      <div><dt>External cap</dt><dd>{card.max_external_quantity} BTC</dd></div>
      <div><dt>Oracle guard</dt><dd>{card.max_oracle_age_seconds}s / {card.max_oracle_drift_bps} bps</dd></div>
    </dl>
    <div className="arena-digest" title={card.mandate_digest}>
      <span>Mandate digest</span><code>{short(card.mandate_digest)}</code>
    </div>
  </>;
}

function AllocationCard({
  summary,
  active,
}: {
  summary: ArenaAllocationSummary;
  active: boolean;
}) {
  return <article className={`arena-allocation ${active ? "active" : ""}`}>
    <div className="arena-card-head">
      <div><p className="eyebrow">{summary.mode.replaceAll("_", " ")}</p><h2>Selected: {sellerLabel(summary.selected_seller)}</h2></div>
      {active && <ArenaStatus value="ACTIVE VIEW" />}
    </div>
    <p><strong>Reason:</strong> {summary.decision_reason}</p>
    <div className="arena-compact-metrics">
      <span>Risk-adjusted declared surplus <strong>{summary.risk_adjusted_surplus}</strong></span>
      <span>Expected failure cost <strong>{summary.expected_failure_cost}</strong></span>
      <span>Internal <strong>{summary.internal_match} BTC</strong></span>
    </div>
    {summary.mode === "GOVERNED" && <p className="arena-policy-note">The result follows Buyer A’s signed risk policy.</p>}
  </article>;
}

function ConditionalLedgerSummary({ data }: { data: StrategicArenaData }) {
  const buyer = data.ledger.find((row) => row.principal_id === data.buyer.principal_id);
  const seller = data.ledger.find((row) => row.principal_id === data.comparison.governed.selected_seller);
  const consumed = data.ledger.every((row) => row.after_consumed === "0") ? "0" : "See ledger";
  if (data.conditional.state === "PARTIAL_INTERNAL_ONLY") {
    return <ul className="arena-state-facts">
      <li><strong>Internal {data.conditional.internal_quantity}:</strong> allocated pending settlement</li>
      <li><strong>External residual {data.conditional.residual_quantity}:</strong> released</li>
      <li><strong>Consumed:</strong> {consumed}</li>
    </ul>;
  }
  if (data.conditional.state === "ABORTED_AND_RELEASED") {
    return <ul className="arena-state-facts">
      <li><strong>Buyer available:</strong> {buyer?.after_available ?? "unavailable"}</li>
      <li><strong>{sellerLabel(data.comparison.governed.selected_seller)} available:</strong> {seller?.after_available ?? "unavailable"}</li>
      <li><strong>Allocated:</strong> {buyer?.after_allocated ?? "unavailable"}</li>
      <li><strong>Reserved:</strong> {buyer?.after_reserved ?? "unavailable"}</li>
      <li><strong>Consumed:</strong> {consumed}</li>
    </ul>;
  }
  if (data.conditional.state === "READY_TO_COMMIT") {
    return <ul className="arena-state-facts">
      <li><strong>Internal pending:</strong> {data.conditional.internal_quantity}</li>
      <li><strong>External residual reserved:</strong> {buyer?.after_reserved ?? data.conditional.residual_quantity}</li>
      <li><strong>Consumed:</strong> {consumed}</li>
    </ul>;
  }
  return <ul className="arena-state-facts">
    <li><strong>Failure:</strong> {data.conditional.authoritative_error || data.conditional.failure_code || "PREFLIGHT_REJECTED"}</li>
    <li><strong>Ledger mutation:</strong> none</li>
    <li><strong>Consumed:</strong> {consumed}</li>
  </ul>;
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    if (!navigator.clipboard) return;
    await navigator.clipboard.writeText(value);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1200);
  };
  return <button className="arena-copy" type="button" onClick={() => void copy()} aria-label={`Copy ${label}`}>
    {copied ? "Copied" : "Copy"}
  </button>;
}

function AuditReceipt({ data }: { data: StrategicArenaData }) {
  const full = JSON.stringify(data.audit, null, 2);
  const digests: Array<[string, string | null]> = [
    ["Allocation input", data.audit.allocation_input_digest],
    ["Governed result", data.audit.governed_result_digest],
    ["Oracle coordination", data.audit.oracle_coordination_digest],
    ["Oracle execution", data.audit.oracle_execution_digest],
    ["Conditional plan", data.audit.plan_digest],
  ];
  return <section className="panel arena-audit">
    <div className="arena-card-head">
      <div><p className="eyebrow">MACHINE-READABLE EVIDENCE</p><h2>Audit receipt</h2></div>
      <CopyButton value={full} label="full audit receipt" />
    </div>
    <div className="arena-audit-grid">
      {digests.map(([label, digest]) => <div key={label}>
        <span>{label}</span><code title={digest || undefined}>{short(digest)}</code>
        {digest && <CopyButton value={digest} label={label} />}
      </div>)}
    </div>
    <details>
      <summary>View Full audit receipt: signer addresses, nonces, versions and disclosures</summary>
      <pre>{full}</pre>
    </details>
  </section>;
}

export function StrategicArena() {
  const [allocationMode, setAllocationMode] = useState<AllocationMode>("GOVERNED");
  const [fillPolicy, setFillPolicy] = useState<FillPolicy>("PARTIAL_OK");
  const [externalCondition, setExternalCondition] = useState<ExternalCondition>("PRICE_LIMIT_BREACH");
  const state = useLoad(
    () => api.strategicArena({
      deterministic_seed: 17,
      allocation_mode: allocationMode,
      fill_policy: fillPolicy,
      external_condition: externalCondition,
    }),
    [allocationMode, fillPolicy, externalCondition],
  );
  const data = state.data;

  return <main className="arena-page">
    <header className="arena-hero">
      <div>
        <p className="eyebrow">INNOVATEX FINALIST · SIGNED FIXTURE ARENA</p>
        <h1>Strategic Coordination Arena</h1>
        <p>Compare price-only matching with governed coordination, then challenge the signed plan under deterministic execution conditions.</p>
      </div>
      <div className="arena-tags" aria-label="Environment boundaries">
        <span>Fixture Simulation</span><span>Fixture Keys Only</span><span>No Real Funds</span><span>No Real Router</span><span>No Real Settlement</span>
      </div>
    </header>

    <section className="panel arena-controls" aria-label="Arena controls">
      <fieldset>
        <legend>Allocation mode</legend>
        <div className="arena-segmented">
          {(["PRICE_ONLY", "GOVERNED"] as AllocationMode[]).map((mode) =>
            <button key={mode} type="button" aria-pressed={allocationMode === mode} onClick={() => setAllocationMode(mode)}>{mode.replaceAll("_", " ")}</button>)}
        </div>
      </fieldset>
      <label>Fill policy<select value={fillPolicy} onChange={(event) => setFillPolicy(event.target.value as FillPolicy)}>
        <option value="PARTIAL_OK">PARTIAL OK</option><option value="ALL_OR_NONE">ALL OR NONE</option>
      </select></label>
      <label>External condition<select value={externalCondition} onChange={(event) => setExternalCondition(event.target.value as ExternalCondition)}>
        <option value="FEASIBLE">FEASIBLE</option><option value="PRICE_LIMIT_BREACH">PRICE LIMIT BREACH</option>
        <option value="STALE_ORACLE">STALE ORACLE</option><option value="EXCESSIVE_DRIFT">EXCESSIVE DRIFT</option>
      </select></label>
    </section>

    {state.loading && <div className="panel muted" role="status">Loading authoritative strategic result…</div>}
    {state.error && <div className="panel disconnected" role="alert"><strong>Strategic arena unavailable</strong><span>{state.error.code}: {state.error.message}</span><button type="button" onClick={() => void state.reload()}>Retry</button></div>}
    {data && <div aria-live="polite">
      <section className="arena-result-strip" aria-label="Coordination result">
        <div><strong>{sellerLabel(data.comparison.active_mode === "PRICE_ONLY" ? data.comparison.price_only.selected_seller : data.comparison.governed.selected_seller)}</strong><span>Selected seller</span></div>
        <div><strong>{data.comparison.governed.internal_match}</strong><span>BTC internal</span></div>
        <div><strong>{data.comparison.governed.residual_buy}</strong><span>BTC residual BUY</span></div>
        <div><strong>{data.comparison.governed.external_quantity_avoided}</strong><span>BTC external flow avoided</span></div>
        <div className="arena-reduction" title={data.comparison.governed.external_flow_reduction_formula}><strong>{data.comparison.governed.external_flow_reduction}</strong><span>External Routed Quantity Reduction: {data.comparison.governed.external_flow_reduction}</span><small>Routed quantity reduction, not profit, fee savings, or cost reduction.</small></div>
        <div><strong>{data.conditional.state}</strong><span>Conditional state</span></div>
      </section>
      <div className="simulation-banner arena-settlement-boundary">READY_TO_COMMIT IS NOT SETTLED · No execution or settlement is performed by this arena.</div>

      <section className="arena-participants">
        <article className="panel arena-buyer">
          <div className="arena-card-head"><div><p className="eyebrow">BUYER A · SIGNED MANDATE</p><h2>{data.buyer.quantity} BTC @ ≤ {data.buyer.limit_price}</h2></div><ArenaStatus value="VERIFIED" /></div>
          <AuthorityDetails card={data.buyer} />
        </article>
        <div className="arena-sellers">
          <div className="arena-section-heading"><div><p className="eyebrow">COMPETING SIGNED INTENTS</p><h2>Seller candidates</h2></div><span>Same 80 BTC quantity · different risk</span></div>
          {data.sellers.map((seller) => <article className={`panel arena-seller ${data.comparison.governed.selected_seller === seller.principal_id ? "governed-pick" : ""}`} key={seller.principal_id}>
            <div className="arena-card-head"><div><strong>{seller.principal_id}</strong><small>ASK {seller.limit_price} · REL {seller.reliability}</small></div>
              {data.comparison.governed.selected_seller === seller.principal_id && <ArenaStatus value="GOVERNED PICK" />}</div>
            <AuthorityDetails card={seller} />
          </article>)}
        </div>
      </section>

      <section className="panel arena-decision">
        <div className="arena-section-heading"><div><p className="eyebrow">SAME INPUTS · DIFFERENT OBJECTIVES</p><h2>Why the winner changes</h2></div><code>{short(data.audit.allocation_input_digest)}</code></div>
        <div className="grid two">
          <AllocationCard summary={data.comparison.price_only} active={data.comparison.active_mode === "PRICE_ONLY"} />
          <AllocationCard summary={data.comparison.governed} active={data.comparison.active_mode === "GOVERNED"} />
        </div>
      </section>

      <section className="panel arena-flow">
        <div className="arena-section-heading"><div><p className="eyebrow">AUTHORITY → RESOURCE STATE</p><h2>Verified coordination flow</h2></div><ArenaStatus value={data.conditional.state} /></div>
        <ol>{data.flow.map((step) => <li key={step.sequence}><span>{step.sequence}</span><div><strong>{step.label}</strong><small>{step.detail}</small></div><ArenaStatus value={step.status} /></li>)}</ol>
      </section>

      <section className="grid two arena-conditional-grid">
        <article className="panel">
          <div className="arena-card-head"><div><p className="eyebrow">CONDITIONAL PREFLIGHT</p><h2>{data.conditional.condition.replaceAll("_", " ")}</h2></div><ArenaStatus value={data.conditional.state} /></div>
          <p className="arena-outcome">{data.conditional.accepted ? "Application-layer checks passed. The plan is ready to commit, but is not settled." : data.conditional.authoritative_error || "The selected policy prevented external completion."}</p>
          <ConditionalLedgerSummary data={data} />
          <dl className="arena-dl"><div><dt>Fill policy</dt><dd>{data.conditional.fill_policy}</dd></div><div><dt>Internal / residual</dt><dd>{data.conditional.internal_quantity} / {data.conditional.residual_quantity} BTC</dd></div><div><dt>Execution Oracle</dt><dd>{data.oracle.execution_price} · epoch {data.oracle.execution_epoch}</dd></div><div><dt>Settlement</dt><dd>NOT PERFORMED</dd></div></dl>
        </article>
        <article className="panel">
          <div className="arena-card-head"><div><p className="eyebrow">ORACLE BOUNDARY</p><h2>{data.oracle.oracle_id}</h2></div><ArenaStatus value={data.oracle.validation_error ? "REJECTED" : "VALID"} /></div>
          <dl className="arena-dl"><div><dt>Coordination snapshot</dt><dd>{data.oracle.coordination_price} · epoch {data.oracle.coordination_epoch}</dd></div><div><dt>Fresh</dt><dd>{String(data.oracle.fresh).toUpperCase()}</dd></div><div><dt>Drift valid</dt><dd>{String(data.oracle.drift_valid).toUpperCase()}</dd></div><div><dt>Failure code</dt><dd>{data.conditional.failure_code || "NONE"}</dd></div></dl>
        </article>
      </section>

      <section className="panel arena-ledger">
        <div className="arena-section-heading"><div><p className="eyebrow">P2-B1 RESOURCE LEDGER</p><h2>Before → after conservation</h2></div><span>Consumed remains zero</span></div>
        <div className="table-wrap"><table><thead><tr><th>Principal</th><th>Available</th><th>Reserved</th><th>Allocated</th><th>Consumed</th><th>Version</th><th>Invariant</th></tr></thead><tbody>
          {data.ledger.map((row) => <tr key={row.mandate_id}><td><strong>{row.principal_id}</strong></td><td>{row.before_available} → {row.after_available}</td><td>{row.before_reserved} → {row.after_reserved}</td><td>{row.before_allocated} → {row.after_allocated}</td><td>{row.before_consumed} → {row.after_consumed}</td><td>{row.version}</td><td>{row.invariant_holds ? "✓ HOLDS" : "× FAILED"}</td></tr>)}
        </tbody></table></div>
      </section>

      <AuditReceipt data={data} />
      <p className="arena-boundary-note">Application-layer EIP-712 and Oracle checks · not policy ZK · not private matching · no production custody or settlement.</p>
    </div>}
  </main>;
}

import type { BatchStatus } from "../api";

export function SettlementSubmission({
  localDemo, configuredChainId, networkMatches, fundingReady, batchStatus, txHash, busy,
  onSettle, onRefresh, onHistory, onStartNew,
}: {
  localDemo: boolean;
  configuredChainId?: number;
  networkMatches: boolean;
  fundingReady: boolean;
  batchStatus: BatchStatus | null;
  txHash: string;
  busy: string;
  onSettle: () => void;
  onRefresh: () => void;
  onHistory: () => void;
  onStartNew: () => void;
}) {
  const retryable = ["READY_TO_SUBMIT", "FAILED_ONCHAIN"].includes(batchStatus?.status ?? "");
  return <section className="private-settlement-panel">
    <p className="eyebrow">STEP 6 · ATOMIC DVP SETTLEMENT</p><h2>Submit the frozen batch</h2>
    <p className="private-settlement-subtle">The connected participant submits server-recomputed calldata through MetaMask. Flask records the transaction hash and follows the receipt. API acceptance or transaction broadcast is never displayed as chain confirmation.</p>
    {!localDemo && <div className="private-settlement-warning inline"><strong>Configured testnet wallet submission</strong><span>Review the chain, settlement contract and calldata destination in MetaMask.</span></div>}
    {localDemo && <div className="private-settlement-warning inline"><strong>Local chain {configuredChainId}</strong><span>The participant wallet submits this transaction. The local operator relay is not exposed by the page.</span></div>}
    <button type="button" disabled={!networkMatches || !retryable || !fundingReady || busy !== ""} onClick={onSettle}>{busy === "settle" ? "Waiting for MetaMask / receipt…" : batchStatus?.status === "FAILED_ONCHAIN" ? "Retry unchanged settleBatch in MetaMask" : "Review and submit settleBatch in MetaMask"}</button>
    {txHash && <div className="private-settlement-state-row"><span>Last wallet transaction</span><code>{txHash}</code><button type="button" className="private-settlement-link" onClick={onRefresh}>Refresh receipt</button></div>}
    {batchStatus?.txHash && <div className="private-settlement-state-row"><span>Backend tracked transaction</span><code>{batchStatus.txHash}</code><b>{batchStatus.status}</b></div>}
    {batchStatus && ["EXPIRED", "CANCELLED"].includes(batchStatus.status) && <p className="private-settlement-error">This immutable batch is no longer submit-ready. Start a new negotiation with fresh intent and allocation signatures.</p>}
    {batchStatus?.errorCode && <p className="private-settlement-error">Settlement error: {batchStatus.errorCode}. Review funding, expiry and participant signatures before retrying.</p>}
    {batchStatus && ["CONFIRMED", "EXPIRED", "CANCELLED"].includes(batchStatus.status) && <button type="button" className="private-settlement-secondary" onClick={onStartNew}>Start a new negotiation</button>}
    <button type="button" className="private-settlement-secondary" onClick={onHistory}>Sync events and refresh history</button>
  </section>;
}

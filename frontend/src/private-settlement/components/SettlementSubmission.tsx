import type { BatchStatus } from "../api";

type VisibleWalletTransaction = {
  hash: string;
  kind: "approval" | "settlement";
  receipt: "pending" | "success" | "reverted" | "invalid";
};

export function SettlementSubmission({
  localDemo, configuredChainId, account, networkMatches, fundingReady, participant,
  batchId, batchHash, batchStatus, walletTransaction, busy,
  onSettle, onRefresh, onHistory, onStartNew,
}: {
  localDemo: boolean;
  configuredChainId?: number;
  account: string;
  networkMatches: boolean;
  fundingReady: boolean;
  participant: boolean;
  batchId: string;
  batchHash: string;
  batchStatus: BatchStatus | null;
  walletTransaction: VisibleWalletTransaction | null;
  busy: string;
  onSettle: () => void;
  onRefresh: () => void;
  onHistory: () => void;
  onStartNew: () => void;
}) {
  const retryable = ["READY_TO_SUBMIT", "FAILED_ONCHAIN"].includes(batchStatus?.status ?? "");
  const disabledReasons: string[] = [];
  if (!account) disabledReasons.push("wallet not connected");
  if (account && !networkMatches) disabledReasons.push("wrong chain");
  if (batchStatus?.status === "EXPIRED") disabledReasons.push("batch expired");
  if (batchStatus && batchStatus.signedCount < batchStatus.requiredSignatureCount) disabledReasons.push(`allocation signatures ${batchStatus.signedCount}/${batchStatus.requiredSignatureCount}`);
  if (account && !participant) disabledReasons.push("current wallet is not a participant");
  if (participant && !fundingReady) disabledReasons.push("current wallet allowance or balance insufficient");
  if (!batchId || !batchHash || !retryable) disabledReasons.push("frozen calldata unavailable");
  if (walletTransaction?.kind === "settlement" && walletTransaction.receipt === "pending") disabledReasons.push("transaction receipt pending");
  const disabled = busy !== "" || disabledReasons.length > 0;
  return <section className="private-settlement-panel">
    <p className="eyebrow">STEP 6 · ATOMIC DVP SETTLEMENT</p><h2>Submit the frozen batch</h2>
    <p className="private-settlement-subtle">The connected participant submits server-recomputed calldata through MetaMask. Flask records the transaction hash and follows the receipt. API acceptance or transaction broadcast is never displayed as chain confirmation.</p>
    {!localDemo && <div className="private-settlement-warning inline"><strong>Configured testnet wallet submission</strong><span>Review the chain, settlement contract and calldata destination in MetaMask.</span></div>}
    {localDemo && <div className="private-settlement-warning inline"><strong>Local chain {configuredChainId}</strong><span>The participant wallet submits this transaction. The local operator relay is not exposed by the page.</span></div>}
    <button type="button" disabled={disabled} onClick={onSettle}>{busy === "settle" ? "Waiting for MetaMask / receipt…" : batchStatus?.status === "FAILED_ONCHAIN" ? "Retry unchanged settleBatch in MetaMask" : "Review and submit settleBatch in MetaMask"}</button>
    {disabledReasons.length > 0 && <div className="private-settlement-error" role="status"><strong>Settlement is not ready:</strong><ul>{disabledReasons.map((reason) => <li key={reason}>{reason}</li>)}</ul></div>}
    {walletTransaction && <div className="private-settlement-state-row"><span>Last wallet transaction ({walletTransaction.kind})</span><code>{walletTransaction.hash}</code><b>{walletTransaction.receipt}</b><button type="button" className="private-settlement-link" onClick={onRefresh}>Refresh receipt</button></div>}
    {batchStatus?.txHash && <div className="private-settlement-state-row"><span>Backend tracked transaction</span><code>{batchStatus.txHash}</code><b>{batchStatus.status}</b></div>}
    {batchStatus?.status === "EXPIRED" && <p className="private-settlement-error">This immutable batch expired. Existing ERC-20 approvals remain onchain until changed by their owners, but the IntentV2, AllocationV2 and BatchPermit cannot be reused. Start a new negotiation.</p>}
    {batchStatus?.status === "CANCELLED" && <p className="private-settlement-error">This immutable batch was cancelled. Start a new negotiation with fresh intent and allocation signatures.</p>}
    {batchStatus?.errorCode && <p className="private-settlement-error">Settlement error: {batchStatus.errorCode}. Review funding, expiry and participant signatures before retrying.</p>}
    {batchStatus && ["CONFIRMED", "EXPIRED", "CANCELLED"].includes(batchStatus.status) && <button type="button" className="private-settlement-secondary" onClick={onStartNew}>Start a new negotiation</button>}
    <button type="button" className="private-settlement-secondary" onClick={onHistory}>Sync events and refresh history</button>
  </section>;
}

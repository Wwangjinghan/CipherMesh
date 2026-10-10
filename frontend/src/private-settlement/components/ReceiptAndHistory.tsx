import type { BatchStatus } from "../api";
import { formatUnitsExact } from "../amounts";

export function ReceiptAndHistory({ batchId, batchHash, batchStatus, history }: {
  batchId: string;
  batchHash: string;
  batchStatus: BatchStatus | null;
  history: Array<Record<string, unknown>>;
}) {
  return <section className="private-settlement-panel">
    <p className="eyebrow">STEP 7 · RECEIPT, EVENTS AND HISTORY</p><h2>Reconcile chain-confirmed results</h2>
    <div className="private-settlement-state-row"><span>Batch status</span><b>{batchStatus?.status ?? "Waiting"}</b></div>
    <div className="private-settlement-state-row"><span>Receipt / block</span><b>{batchStatus?.receiptStatus === 1 ? `success · ${batchStatus.blockNumber ?? "indexing"}` : batchStatus?.receiptStatus === 0 ? "reverted" : "pending / not indexed"}</b></div>
    <div className="private-settlement-state-row"><span>Batch ID</span><code>{batchId}</code></div><div className="private-settlement-state-row"><span>Batch hash</span><code>{batchHash}</code></div>
    {batchStatus?.status === "CONFIRMED" && <div className="private-settlement-success-note">The Flask indexer observed BatchSettled. Personal FillSettled history below comes from canonical chain logs.</div>}
    <div className="private-settlement-history">{history.map((entry, index) => {
      const args = (entry.args ?? {}) as Record<string, unknown>;
      const fillSummary = entry.event === "FillSettled"
        ? `${formatUnitsExact(String(args.quantityBaseAtoms), 8)} tBTC → ${formatUnitsExact(String(args.quoteAmountAtoms), 6)} tUSDC`
        : "Nonce or batch event";
      return <div key={`${String(entry.txHash)}-${String(entry.logIndex)}-${index}`}><b>{String(entry.event)}</b><code>{String(entry.txHash)}</code><span>{fillSummary} · block {String(entry.blockNumber)} · log {String(entry.logIndex)}</span></div>;
    })}{history.length === 0 && <p className="private-settlement-subtle">No indexed chain history for the connected wallet yet.</p>}</div>
  </section>;
}

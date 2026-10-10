import type { SideCounts } from "./types";
import { shortValue } from "./types";

export function BatchPreparationStatus({ draftCount, sideCounts, requestKey, requestState, busy, batchExists, onPrepare }: {
  draftCount: number;
  sideCounts: SideCounts;
  requestKey: string;
  requestState: string;
  busy: string;
  batchExists: boolean;
  onPrepare: () => void;
}) {
  return <section className="private-settlement-panel">
    <p className="eyebrow">STEP 3 · VERIFY, CHECK AND MATCH</p><h2>Prepare the three-participant batch</h2>
    <div className="private-settlement-counts"><span><b>{draftCount}</b> signed intents staged</span><span><b>{sideCounts.buys}</b> BUY</span><span><b>{sideCounts.sells}</b> SELL</span></div>
    <p className="private-settlement-subtle">A batch needs at least two BUY wallets and one SELL wallet. Only signed participant counts and the connected wallet's own intent are displayed.</p>
    <button type="button" disabled={draftCount < 3 || sideCounts.buys < 2 || sideCounts.sells < 1 || busy !== "" || batchExists} onClick={onPrepare}>{busy === "prepare" ? "Verifying real proofs and matching…" : "Verify evidence and prepare batch"}</button>
    {requestKey && <div className="private-settlement-state-row"><span>Prepare request</span><b>{requestState || "PENDING"}</b><small>{shortValue(requestKey)}</small></div>}
    <p className="private-settlement-subtle">Flask verifies each proof against its configured artifact. It then performs separate wallet-signature, signal/side, token, policy, integer, nonce and deadline checks before deterministic matching. These application checks are not claims made by the EZKL circuit.</p>
  </section>;
}

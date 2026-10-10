import type { BatchStatus, PrivateSettlementConfig, UserAllocationPackage } from "../api";
import { formatPrice, formatUnitsExact } from "../amounts";
import { shortValue } from "./types";

export function AllocationReview({
  batchId, batchHash, batchStatus, allocation, account, config, busy, networkMatches,
  ownDebit, ownCredit, payDecimals, receiveDecimals, receiveToken, onSign, onDecline,
}: {
  batchId: string;
  batchHash: string;
  batchStatus: BatchStatus | null;
  allocation: UserAllocationPackage | null;
  account: string;
  config: PrivateSettlementConfig | null;
  busy: string;
  networkMatches: boolean;
  ownDebit: bigint;
  ownCredit: bigint;
  payDecimals: number;
  receiveDecimals: number;
  receiveToken: string;
  onSign: () => void;
  onDecline: () => void;
}) {
  return <section className="private-settlement-panel">
    <p className="eyebrow">STEP 4 · REVIEW AND AUTHORIZE YOUR ALLOCATION</p><h2>Frozen batch <code>{shortValue(batchId)}</code></h2>
    <div className="private-settlement-batch-top"><div><span>Batch hash</span><code>{batchHash}</code></div><div><span>Batch state</span><b className={`private-settlement-state state-${batchStatus?.status.toLowerCase()}`}>{batchStatus?.status || "Loading…"}</b></div></div>
    <div className="private-settlement-sign-progress"><strong>{batchStatus?.signedCount ?? 0} / {batchStatus?.requiredSignatureCount ?? 3} allocation signatures</strong><span>Only counts are shared. Other participants' complete intents, signatures and personal allocations are not displayed.</span></div>
    {allocation && <div className="private-settlement-allocation">
      <div className="private-settlement-allocation-heading"><div><span className="private-settlement-role">YOUR {allocation.privateAllocation.side}</span><h3>Review exact batch fills</h3></div><code>{shortValue(allocation.privateAllocation.intentId)}</code></div>
      <div className="private-settlement-allocation-grid">
        <div><span>Original order</span><b>{formatUnitsExact(allocation.privateAllocation.originalQuantityBaseAtoms, config?.baseDecimals ?? 8)} tBTC</b></div>
        <div><span>Filled</span><b>{formatUnitsExact(allocation.privateAllocation.filledQuantityBaseAtoms, config?.baseDecimals ?? 8)} tBTC</b></div>
        <div><span>Unfilled</span><b>{formatUnitsExact(allocation.privateAllocation.unfilledQuantityBaseAtoms, config?.baseDecimals ?? 8)} tBTC</b></div>
        <div><span>Your limit</span><b>{formatPrice(allocation.privateAllocation.limitPriceQuoteAtomsPerBaseAtom, config?.quoteDecimals ?? 6, config?.baseDecimals ?? 8)} tUSDC / tBTC</b></div>
        <div><span>Uniform clearing price</span><b>{formatPrice(allocation.privateAllocation.clearingPriceQuoteAtomsPerBaseAtom, config?.quoteDecimals ?? 6, config?.baseDecimals ?? 8)} tUSDC / tBTC</b></div>
        <div><span>Actual pay</span><b>{formatUnitsExact(ownDebit, payDecimals)} {allocation.privateAllocation.side === "BUY" ? "tUSDC" : "tBTC"}</b></div>
        <div><span>Maximum pay</span><b>{formatUnitsExact(allocation.privateAllocation.maxPayAtoms, payDecimals)} {allocation.privateAllocation.side === "BUY" ? "tUSDC" : "tBTC"}</b></div>
        <div><span>Actual receive</span><b>{formatUnitsExact(ownCredit, receiveDecimals)} {receiveToken}</b></div>
        <div><span>Minimum receive</span><b>{formatUnitsExact(allocation.privateAllocation.minReceiveAtoms, receiveDecimals)} {receiveToken}</b></div>
      </div>
      <div className="private-settlement-fill-list">{allocation.privateAllocation.fills.map((fill, index) => <span key={`${fill.quantityBaseAtoms}-${index}`}>Fill {index + 1}: {formatUnitsExact(fill.quantityBaseAtoms, 8)} tBTC × {formatPrice(fill.priceQuoteAtomsPerBaseAtom, 6, 8)} = {formatUnitsExact(fill.quoteAmountAtoms, 6)} tUSDC</span>)}</div>
      <div className="private-settlement-consent">AllocationV2 authorizes these exact fills, debits, credits, nonce and deadline. It is separate from IntentV2, ERC-20 allowance and the settlement transaction.</div>
      {allocation.signature ? <div className="private-settlement-success-note">This wallet's AllocationV2 signature is verified and stored by Flask.</div> : <div className="private-settlement-actions"><button type="button" disabled={!networkMatches || allocation.status !== "AWAITING_USER_SIGNATURES" || busy !== ""} onClick={onSign}>{busy === "allocation" ? "Waiting for MetaMask…" : "Sign frozen AllocationV2 in MetaMask"}</button><button type="button" className="private-settlement-danger" disabled={!networkMatches || allocation.status !== "AWAITING_USER_SIGNATURES" || busy !== ""} onClick={onDecline}>Decline this batch</button></div>}
    </div>}
    {!allocation && account && <p className="private-settlement-subtle">This account has no personal allocation in the current batch. Select one of the signed participant wallets in MetaMask, then refresh safely.</p>}
  </section>;
}

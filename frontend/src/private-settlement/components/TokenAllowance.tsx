import { formatUnitsExact } from "../amounts";

export function TokenAllowance({
  side, ownDebit, payDecimals, balance, allowance, amountsLoaded, allocationSigned,
  networkMatches, fundingReady, approvalConfirmed, busy, onApprove,
}: {
  side: "BUY" | "SELL";
  ownDebit: bigint;
  payDecimals: number;
  balance: bigint;
  allowance: bigint;
  amountsLoaded: boolean;
  allocationSigned: boolean;
  networkMatches: boolean;
  fundingReady: boolean;
  approvalConfirmed: boolean;
  busy: string;
  onApprove: () => void;
}) {
  const token = side === "BUY" ? "tUSDC" : "tBTC";
  return <section className="private-settlement-panel">
    <p className="eyebrow">STEP 5 · TOKEN ALLOWANCE</p><h2>Approve the exact token debit</h2>
    <div className="private-settlement-separation"><div><strong>1 · Approve token use</strong><span>ERC-20 allowance to the configured settlement contract.</span></div><div><strong>2 · Allocation authorization</strong><span>AllocationV2 covers exact fills and amounts.</span></div><div><strong>3 · Settlement transaction</strong><span>One atomic settleBatch after all signatures.</span></div></div>
    <div className="private-settlement-funding"><span>{token} required</span><b>{formatUnitsExact(ownDebit, payDecimals)} · balance {amountsLoaded ? formatUnitsExact(balance, payDecimals) : "reading"} · allowance {amountsLoaded ? formatUnitsExact(allowance, payDecimals) : "reading"}</b></div>
    <button type="button" disabled={!networkMatches || !allocationSigned || busy !== "" || fundingReady || balance < ownDebit} onClick={onApprove}>{busy === "approve" ? "Waiting for token transaction…" : approvalConfirmed ? "Required allowance confirmed" : fundingReady ? "Required allowance is sufficient onchain" : "Approve exact debit in MetaMask"}</button>
    {amountsLoaded && balance < ownDebit && <p className="private-settlement-error">Insufficient {token} balance. Fund this participant wallet, then refresh balances before settlement.</p>}
  </section>;
}

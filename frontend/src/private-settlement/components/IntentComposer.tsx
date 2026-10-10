export function IntentComposer({
  account, networkMatches, side, quantity, limitPrice, maxPay, minReceive,
  proofName, proofReady, busy, batchExists,
  onSide, onQuantity, onLimitPrice, onMaxPay, onMinReceive, onProof, onExample, onSign,
}: {
  account: string;
  networkMatches: boolean;
  side: "BUY" | "SELL";
  quantity: string;
  limitPrice: string;
  maxPay: string;
  minReceive: string;
  proofName: string;
  proofReady: boolean;
  busy: string;
  batchExists: boolean;
  onSide: (value: "BUY" | "SELL") => void;
  onQuantity: (value: string) => void;
  onLimitPrice: (value: string) => void;
  onMaxPay: (value: string) => void;
  onMinReceive: (value: string) => void;
  onProof: (file?: File) => void;
  onExample: (which: "buyerA" | "buyerB" | "seller") => void;
  onSign: () => void;
}) {
  return <section className="private-settlement-panel">
    <p className="eyebrow">STEP 2 · CREATE AND SIGN INTENT</p><h2>Add this wallet's private intent</h2>
    <p className="private-settlement-subtle">Amounts use exact token units: tBTC has 8 decimals and tUSDC has 6. Transfer values never use JavaScript floating point.</p>
    <div className="private-settlement-example-row"><button type="button" className="private-settlement-link" onClick={() => onExample("buyerA")}>Load buyer example A</button><button type="button" className="private-settlement-link" onClick={() => onExample("buyerB")}>Buyer example B</button><button type="button" className="private-settlement-link" onClick={() => onExample("seller")}>Seller example</button></div>
    <div className="private-settlement-form">
      <label>Direction<select value={side} onChange={(event) => onSide(event.target.value as "BUY" | "SELL")}><option value="BUY">BUY tBTC using tUSDC</option><option value="SELL">SELL tBTC for tUSDC</option></select></label>
      <label>Original tBTC quantity<input value={quantity} onChange={(event) => onQuantity(event.target.value)} inputMode="decimal" /></label>
      <label>Limit price (tUSDC / tBTC)<input value={limitPrice} onChange={(event) => onLimitPrice(event.target.value)} inputMode="decimal" /></label>
      <label>Maximum pay ({side === "BUY" ? "tUSDC" : "tBTC"})<input value={maxPay} onChange={(event) => onMaxPay(event.target.value)} inputMode="decimal" /></label>
      <label>Minimum receive ({side === "BUY" ? "tBTC" : "tUSDC"})<input value={minReceive} onChange={(event) => onMinReceive(event.target.value)} inputMode="decimal" /></label>
      <label className="private-settlement-proof-label">Real EZKL proof JSON<input type="file" accept=".json,application/json" onChange={(event) => onProof(event.target.files?.[0])} /><small>{proofName || "Generate with scripts/generate-private-settlement-proof.py. Proof bytes go to the isolated Flask worker for genuine verification."}</small></label>
    </div>
    <button type="button" disabled={!account || !networkMatches || !proofReady || busy !== "" || batchExists} onClick={onSign}>{busy === "intent" ? "Waiting for MetaMask…" : "Review and sign IntentV2"}</button>
    <div className="private-settlement-privacy-note">Only this wallet's draft is shown. Proof bytes remain in memory until submission and are not stored in browser history. Keep the unauthenticated Flask service on localhost or a controlled network.</div>
  </section>;
}

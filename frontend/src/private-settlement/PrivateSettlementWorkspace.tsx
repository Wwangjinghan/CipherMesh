import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { privateSettlementApi, type BatchStatus, type PrivateSettlementConfig, type PrivateSettlementIntent, type UserAllocationPackage } from "./api";
import { formatPrice, formatUnitsExact, parsePriceAtoms, parseUnitsExact } from "./amounts";
import { approveExact, requireWallet, tokenAllowance, tokenBalance, waitReceipt } from "./wallet";
import "./PrivateSettlementWorkspace.css";

type Draft = { intent: PrivateSettlementIntent; signature: string; proofHex: string; side: "BUY" | "SELL" };
type WalletAmount = { base: bigint; quote: bigint; baseAllowance: bigint; quoteAllowance: bigint };

const BUYER_A = { side: "BUY" as const, quantity: "6", limit: "66000", maxPay: "400000", minReceive: "4.5" };
const BUYER_B = { side: "BUY" as const, quantity: "4", limit: "65000", maxPay: "270000", minReceive: "3" };
const SELLER = { side: "SELL" as const, quantity: "8", limit: "64000", maxPay: "8", minReceive: "500000" };

function randomNonce(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return BigInt(`0x${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`).toString();
}

function short(value: string): string { return `${value.slice(0, 8)}…${value.slice(-6)}`; }
function atoms(value: string | number | bigint): bigint { return BigInt(value); }

function userError(error: unknown): string {
  if (error && typeof error === "object" && "code" in error && (error as { code: unknown }).code === 4001) return "You rejected the MetaMask request. No signature or transaction was submitted.";
  return error instanceof Error ? error.message : "The wallet or backend request failed.";
}

async function signTypedData(owner: string, typedData: unknown): Promise<string> {
  const signature = await requireWallet().request({
    method: "eth_signTypedData_v4",
    params: [owner, JSON.stringify(typedData)],
  });
  if (typeof signature !== "string") throw new Error("MetaMask did not return a signature.");
  return signature;
}

export function PrivateSettlementWorkspace() {
  const [config, setConfig] = useState<PrivateSettlementConfig | null>(null);
  const [account, setAccount] = useState("");
  const [chainId, setChainId] = useState<bigint | null>(null);
  const [walletAmounts, setWalletAmounts] = useState<WalletAmount | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [quantity, setQuantity] = useState(BUYER_A.quantity);
  const [limitPrice, setLimitPrice] = useState(BUYER_A.limit);
  const [maxPay, setMaxPay] = useState(BUYER_A.maxPay);
  const [minReceive, setMinReceive] = useState(BUYER_A.minReceive);
  const [proofName, setProofName] = useState("");
  const [proofHex, setProofHex] = useState("");
  const [batchId, setBatchId] = useState("");
  const [batchHash, setBatchHash] = useState("");
  const [batchStatus, setBatchStatus] = useState<BatchStatus | null>(null);
  const [ownAllocation, setOwnAllocation] = useState<UserAllocationPackage | null>(null);
  const [history, setHistory] = useState<Array<Record<string, unknown>>>([]);
  const [requestKey, setRequestKey] = useState("");
  const [requestState, setRequestState] = useState("");
  const [txHash, setTxHash] = useState("");
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const lastAccount = useRef("");

  const networkMatches = Boolean(config && chainId === BigInt(config.chainId));
  const localDemo = Boolean(config && config.chainId === 31337 && ["localhost", "127.0.0.1"].includes(window.location.hostname));
  const sideCounts = useMemo(() => ({
    buys: drafts.filter((draft) => draft.side === "BUY").length,
    sells: drafts.filter((draft) => draft.side === "SELL").length,
  }), [drafts]);

  const refreshFunds = useCallback(async () => {
    if (!config || !account || !networkMatches) { setWalletAmounts(null); return; }
    try {
      const [base, quote, baseAllowance, quoteAllowance] = await Promise.all([
        tokenBalance(config.baseToken, account), tokenBalance(config.quoteToken, account),
        tokenAllowance(config.baseToken, account, config.settlementContract),
        tokenAllowance(config.quoteToken, account, config.settlementContract),
      ]);
      setWalletAmounts({ base, quote, baseAllowance, quoteAllowance });
    } catch (cause) { setError(userError(cause)); }
  }, [config, account, networkMatches]);

  useEffect(() => {
    let alive = true;
    try {
      const saved = sessionStorage.getItem("ciphermesh-private-settlement-v2-batch");
      if (saved) {
        const parsed = JSON.parse(saved) as { batchId?: string; batchHash?: string; txHash?: string };
        if (parsed.batchId && parsed.batchHash) {
          setBatchId(parsed.batchId); setBatchHash(parsed.batchHash);
          if (parsed.txHash) setTxHash(parsed.txHash);
        }
      }
    } catch { sessionStorage.removeItem("ciphermesh-private-settlement-v2-batch"); }
    void privateSettlementApi.config().then((value) => { if (alive) setConfig(value); }).catch((cause) => { if (alive) setError(userError(cause)); });
    const provider = window.ethereum;
    if (!provider) return () => { alive = false; };
    void provider.request({ method: "eth_accounts" }).then((accounts) => {
      if (alive && Array.isArray(accounts) && typeof accounts[0] === "string") {
        lastAccount.current = accounts[0];
        setAccount(accounts[0]);
      }
    }).catch(() => undefined);
    void provider.request({ method: "eth_chainId" }).then((chain) => {
      if (alive && typeof chain === "string") setChainId(BigInt(chain));
    }).catch(() => undefined);
    const accountChanged = (...args: unknown[]) => {
      const accounts = args[0];
      const next = Array.isArray(accounts) && typeof accounts[0] === "string" ? accounts[0] : "";
      if (lastAccount.current && next.toLowerCase() !== lastAccount.current.toLowerCase()) {
        // The server owns completed signatures. Drop only this page's stale signing prompt and wallet data.
        setOwnAllocation(null); setWalletAmounts(null); setHistory([]); setMessage("Wallet changed. The prior wallet's local signing prompt was cleared.");
      }
      lastAccount.current = next;
      setAccount(next);
    };
    const chainChanged = (...args: unknown[]) => {
      const next = args[0];
      if (typeof next === "string") { setChainId(BigInt(next)); setOwnAllocation(null); setWalletAmounts(null); }
    };
    provider.on?.("accountsChanged", accountChanged);
    provider.on?.("chainChanged", chainChanged);
    return () => {
      alive = false;
      provider.removeListener?.("accountsChanged", accountChanged);
      provider.removeListener?.("chainChanged", chainChanged);
    };
  }, []);

  useEffect(() => {
    if (batchId && batchHash) sessionStorage.setItem("ciphermesh-private-settlement-v2-batch", JSON.stringify({ batchId, batchHash, txHash }));
  }, [batchId, batchHash, txHash]);

  const refreshBatch = useCallback(async () => {
    if (!batchId) return;
    try {
      const state = await privateSettlementApi.status(batchId);
      setBatchStatus(state);
      if (state.status === "EXPIRED" || state.status === "CANCELLED") {
        setOwnAllocation(null);
      } else if (account) {
        try { setOwnAllocation(await privateSettlementApi.allocation(batchId, account)); }
        catch (cause) {
          if (cause instanceof Error && cause.message.includes("BATCH_PARTICIPANT_NOT_FOUND")) setOwnAllocation(null);
          else if (!(cause instanceof Error && cause.message.includes("BATCH_NOT_SIGNABLE"))) throw cause;
        }
      }
      if (state.status === "CONFIRMED" && account) setHistory((await privateSettlementApi.history(account)).events);
    } catch (cause) { setError(userError(cause)); }
  }, [batchId, account]);

  useEffect(() => {
    if (!batchId) return;
    void refreshBatch();
    const timer = window.setInterval(() => { void refreshBatch(); }, 4000);
    return () => window.clearInterval(timer);
  }, [batchId, refreshBatch]);

  useEffect(() => { void refreshFunds(); }, [refreshFunds]);

  const connectWallet = async () => {
    setError("");
    try {
      const result = await requireWallet().request({ method: "eth_requestAccounts" });
      const chain = await requireWallet().request({ method: "eth_chainId" });
      if (Array.isArray(result) && typeof result[0] === "string") {
        if (lastAccount.current && lastAccount.current.toLowerCase() !== result[0].toLowerCase()) {
          setOwnAllocation(null); setWalletAmounts(null); setHistory([]);
        }
        setAccount(result[0]); lastAccount.current = result[0];
      }
      if (typeof chain === "string") setChainId(BigInt(chain));
    } catch (cause) { setError(userError(cause)); }
  };

  const switchNetwork = async () => {
    if (!config) return;
    setError("");
    try {
      const chainHex = `0x${config.chainId.toString(16)}`;
      await requireWallet().request({ method: "wallet_switchEthereumChain", params: [{ chainId: chainHex }] });
      setChainId(BigInt(config.chainId));
    } catch (cause) {
      if (cause && typeof cause === "object" && "code" in cause && (cause as { code: unknown }).code === 4902 && localDemo) {
        try {
          await requireWallet().request({ method: "wallet_addEthereumChain", params: [{
            chainId: "0x7a69", chainName: "CipherMesh Local Test EVM",
            rpcUrls: ["http://127.0.0.1:8545"], nativeCurrency: { name: "Test Ether", symbol: "ETH", decimals: 18 },
          }] });
          setChainId(BigInt(config.chainId));
        } catch (addError) { setError(userError(addError)); }
      } else setError(userError(cause));
    }
  };

  const handleProof = async (file?: File) => {
    setError(""); setProofHex(""); setProofName("");
    if (!file) return;
    if (file.size === 0 || file.size > 2_000_000 || !file.name.toLowerCase().endsWith(".json")) {
      setError("Select one real EZKL proof JSON file up to 2 MB. Fixture and mock proof files are not accepted by this page."); return;
    }
    const bytes = new Uint8Array(await file.arrayBuffer());
    setProofHex(Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join(""));
    setProofName(file.name);
  };

  const stageIntent = async () => {
    if (!account || !config) { setError("Connect a MetaMask account first."); return; }
    if (!networkMatches) { setError("Switch MetaMask to the configured Private Settlement chain first."); return; }
    if (!proofHex) { setError("Upload a real proof generated by scripts/generate-private-settlement-proof.py."); return; }
    if (drafts.some((draft) => draft.intent.owner.toLowerCase() === account.toLowerCase())) {
      setError("This wallet already has an intent in the current batch. Use another account or start a new batch."); return;
    }
    setBusy("intent"); setError(""); setMessage("");
    try {
      const quantityAtoms = parseUnitsExact(quantity, config.baseDecimals);
      const priceAtoms = parsePriceAtoms(limitPrice, config.quoteDecimals, config.baseDecimals);
      const payAtoms = parseUnitsExact(maxPay, side === "BUY" ? config.quoteDecimals : config.baseDecimals);
      const receiveAtoms = parseUnitsExact(minReceive, side === "BUY" ? config.baseDecimals : config.quoteDecimals);
      const deadline = Math.floor(Date.now() / 1000) + 1800;
      const packageData = await privateSettlementApi.intentTypedData({
        owner: account, side, quantityBaseAtoms: quantityAtoms.toString(),
        limitPriceQuoteAtomsPerBaseAtom: priceAtoms.toString(), maxPayAtoms: payAtoms.toString(),
        minReceiveAtoms: receiveAtoms.toString(), nonce: randomNonce(), deadline: String(deadline),
      });
      const signature = await signTypedData(account, packageData.typedData);
      setDrafts((old) => [...old, { intent: packageData.intent, signature, proofHex, side }]);
      setProofHex(""); setProofName("");
      setMessage(`${side} intent signed by ${short(account)}. Keep this page open while the other wallets add their orders.`);
    } catch (cause) { setError(userError(cause)); }
    finally { setBusy(""); }
  };

  const prepareBatch = async () => {
    if (drafts.length < 3 || new Set(drafts.map((draft) => draft.intent.owner.toLowerCase())).size !== drafts.length
        || sideCounts.buys < 2 || sideCounts.sells < 1) {
      setError("Add three different wallets with at least two BUY intents and one SELL intent."); return;
    }
    setBusy("prepare"); setError(""); setMessage("");
    const key = requestKey && requestState !== "REJECTED" && requestState !== "REJECTED_OR_UNKNOWN"
      ? requestKey : `ciphermesh-private-settlement-v2-${crypto.randomUUID()}`;
    setRequestKey(key); setRequestState("PROOF_PENDING");
    try {
      const prepared = await privateSettlementApi.prepare(key, drafts.map(({ intent, signature, proofHex: proof }) => ({ intent, signature, proofHex: proof })));
      setBatchId(prepared.batch.batchId); setBatchHash(prepared.batchHash); setRequestState("AWAITING_USER_SIGNATURES");
      setDrafts([]); setMessage("The Flask service verified all uploaded proofs, checked the signed intents, matched the batch and froze its contents.");
    } catch (cause) {
      setError(userError(cause));
      try { const state = await privateSettlementApi.requestStatus(key); setRequestState(state.status); }
      catch { setRequestState("REJECTED_OR_UNKNOWN"); }
    } finally { setBusy(""); }
  };

  const signAllocation = async () => {
    if (!account || !ownAllocation || !batchId) return;
    setBusy("allocation"); setError(""); setMessage("");
    try {
      const signature = await signTypedData(account, ownAllocation.allocationTypedData);
      await privateSettlementApi.submitAllocationSignature(batchId, account, signature);
      await refreshBatch(); setMessage("Allocation signature verified and stored by Flask. This signs only your frozen fills and token amounts.");
    } catch (cause) { setError(userError(cause)); }
    finally { setBusy(""); }
  };

  const refreshHistory = async () => {
    if (!account) return;
    try { setHistory((await privateSettlementApi.history(account)).events); await refreshBatch(); }
    catch (cause) { setError(userError(cause)); }
  };

  const payToken = ownAllocation?.privateAllocation.side === "BUY" ? config?.quoteToken : config?.baseToken;
  const payDecimals = ownAllocation?.privateAllocation.side === "BUY" ? config?.quoteDecimals : config?.baseDecimals;
  const payAtoms = ownAllocation ? atoms(ownAllocation.allocation.baseDebitAtoms as string | number) + atoms(ownAllocation.allocation.quoteDebitAtoms as string | number) : 0n;
  const currentBalance = walletAmounts && ownAllocation?.privateAllocation.side === "BUY" ? walletAmounts.quote : walletAmounts?.base ?? 0n;
  const currentAllowance = walletAmounts && ownAllocation?.privateAllocation.side === "BUY" ? walletAmounts.quoteAllowance : walletAmounts?.baseAllowance ?? 0n;
  const fundingReady = Boolean(ownAllocation && currentBalance >= payAtoms && currentAllowance >= payAtoms);

  const approveTokens = async () => {
    if (!config || !account || !ownAllocation || !payToken) return;
    if (currentBalance < payAtoms) { setError("Wallet balance is below this signed allocation. Settlement cannot proceed until the wallet is funded."); return; }
    const amount = currentAllowance >= payAtoms ? 0n : payAtoms;
    if (amount === 0n) { setMessage("Allowance already covers exactly the required spend; the contract still caps actual transfer to the signed amount."); return; }
    setBusy("approve"); setError(""); setMessage("");
    try {
      const hash = await approveExact(payToken, config.settlementContract, account, amount);
      setTxHash(hash); setMessage(`MetaMask submitted token approval ${short(hash)}. Waiting for the token receipt.`);
      const receipt = await waitReceipt(hash);
      if (receipt.status !== 1n) throw new Error("Token approval reverted. No settlement was attempted.");
      await refreshFunds(); setMessage("Token allowance confirmed. This approved token use only; it did not sign your allocation or settle the batch.");
    } catch (cause) { setError(userError(cause)); }
    finally { setBusy(""); }
  };

  const settle = async () => {
    if (!config || !account || !batchId || !batchStatus) return;
    if (!networkMatches) { setError("Switch to the configured Private Settlement chain before submitting settlement."); return; }
    if (batchStatus.status !== "READY_TO_SUBMIT" && batchStatus.status !== "FAILED_ONCHAIN") { setError("The server has not marked this frozen batch ready or safely retryable."); return; }
    if (!fundingReady) { setError("Your balance and allowance must cover the exact signed debit before settlement."); return; }
    setBusy("settle"); setError(""); setMessage("");
    try {
      const transaction = await privateSettlementApi.calldata(batchId);
      if (transaction.chainId !== config.chainId || transaction.to.toLowerCase() !== config.settlementContract.toLowerCase()
          || transaction.batchHash.toLowerCase() !== batchHash.toLowerCase()) throw new Error("Server calldata does not match this network, contract, or frozen batch hash.");
      setMessage("Review the frozen settleBatch call in MetaMask. This transaction submits the already signed batch; it does not change its contents.");
      const hash = await requireWallet().request({ method: "eth_sendTransaction", params: [{
        from: account, to: transaction.to, value: transaction.value, data: transaction.data,
      }] });
      if (typeof hash !== "string") throw new Error("MetaMask did not return a settlement transaction hash.");
      setTxHash(hash); setMessage(`Settlement transaction ${short(hash)} submitted. Waiting for its receipt; this is not yet confirmation.`);
      let tracked = false;
      for (let attempt = 0; attempt < 8; attempt += 1) {
        try {
          await privateSettlementApi.recordWalletTransaction(batchId, account, hash);
          tracked = true;
          break;
        } catch (cause) {
          if (!(cause instanceof Error && cause.message.includes("WALLET_TX_NOT_FOUND")) || attempt === 7) throw cause;
          await new Promise((resolve) => window.setTimeout(resolve, 500));
        }
      }
      if (!tracked) throw new Error("The settlement transaction is not visible to the configured RPC yet. Keep its hash and retry status tracking.");
      const receipt = await waitReceipt(hash);
      if (receipt.status !== 1n) {
        await refreshBatch();
        throw new Error("Settlement transaction reverted. The frozen batch remains unchanged; review the error, allowance and expiry before retrying.");
      }
      await privateSettlementApi.sync();
      const finalState = await privateSettlementApi.status(batchId); setBatchStatus(finalState);
      const matchingEvent = finalState.events.some((event) => event.event === "BatchSettled" && event.txHash.toLowerCase() === hash.toLowerCase());
      if (finalState.status !== "CONFIRMED" || !matchingEvent) {
        setMessage("Transaction receipt succeeded. V2 event indexing is still catching up; the page will keep checking before showing confirmed.");
      } else {
        setMessage("Batch settled and confirmed by the Flask V2 event indexer.");
      }
      await refreshFunds(); await refreshHistory();
    } catch (cause) { setError(userError(cause)); }
    finally { setBusy(""); }
  };

  const cancelOffchain = async () => {
    if (!account || !batchId || !ownAllocation) return;
    setBusy("decline"); setError("");
    try {
      const signature = await signTypedData(account, ownAllocation.declineTypedData);
      const body = await privateSettlementApi.decline(batchId, account,
        ownAllocation.declineTypedData.message.deadline as string | number, signature);
      setBatchStatus(body); setOwnAllocation(null); setMessage("This signed the batch's offchain refusal and canceled the whole pending proposal. It did not cancel a chain nonce.");
    } catch (cause) { setError(userError(cause)); }
    finally { setBusy(""); }
  };

  const loadExample = (which: "buyerA" | "buyerB" | "seller") => {
    const example = which === "seller" ? SELLER : which === "buyerB" ? BUYER_B : BUYER_A;
    setSide(example.side); setQuantity(example.quantity); setLimitPrice(example.limit); setMaxPay(example.maxPay); setMinReceive(example.minReceive);
  };

  const startNewBatch = () => {
    if (!batchStatus || !["CONFIRMED", "EXPIRED", "CANCELLED"].includes(batchStatus.status)) return;
    setBatchId(""); setBatchHash(""); setBatchStatus(null); setOwnAllocation(null); setDrafts([]);
    setRequestKey(""); setRequestState(""); setTxHash(""); sessionStorage.removeItem("ciphermesh-private-settlement-v2-batch");
    setMessage("Started a new proposal. Add fresh signed intents and proof files; the prior chain history remains queryable.");
  };

  const ownDebit = ownAllocation ? atoms(ownAllocation.allocation.baseDebitAtoms as string | number) + atoms(ownAllocation.allocation.quoteDebitAtoms as string | number) : 0n;
  const ownCredit = ownAllocation ? atoms(ownAllocation.allocation.baseCreditAtoms as string | number) + atoms(ownAllocation.allocation.quoteCreditAtoms as string | number) : 0n;
  const actualReceiveToken = ownAllocation?.privateAllocation.side === "BUY" ? "tBTC" : "tUSDC";
  const actualReceiveDecimals = ownAllocation?.privateAllocation.side === "BUY" ? config?.baseDecimals ?? 8 : config?.quoteDecimals ?? 6;

  return <main className="private-settlement-page">
    <header className="page-header"><div><p className="eyebrow">Private Batch Settlement · V2 DvP</p><h1>Private negotiation and settlement</h1><p>Three wallets create signed private intents, verify evidence, authorize their exact allocations, and settle the frozen batch in one MetaMask transaction.</p></div><span className="private-settlement-pill">ATOMIC V2 DVP</span></header>
    <section className="private-settlement-warning"><strong>Research prototype</strong><span>Experimental verification boundary. Current artifact check mode: UNSAFE. EZKL proof verified offchain. The settlement contract verifies the service permit; it does not verify the EZKL proof.</span></section>

    <section className="private-settlement-panel private-settlement-wallet">
      <div><p className="eyebrow">STEP 1 · WALLET AND NETWORK</p><h2>{account ? "Wallet connected" : "Connect a MetaMask wallet"}</h2>
        <p className="private-settlement-subtle">Each participant connects their own wallet. Account changes clear the old account's local allocation prompt; signed server state remains queryable.</p></div>
      <button type="button" onClick={() => void connectWallet()}>{account ? "Reconnect wallet" : "Connect MetaMask"}</button>
      <div className="private-settlement-wallet-meta"><span>Account <b>{account || "Not connected"}</b></span><span>Network <b>{chainId === null ? "Unknown" : `${chainId}${networkMatches ? " · configured" : " · switch required"}`}</b></span><span>Role <b>{ownAllocation?.privateAllocation.side ?? (drafts.find((draft) => draft.intent.owner.toLowerCase() === account.toLowerCase())?.side ?? "Not assigned")}</b></span></div>
      {config && !networkMatches && <button className="private-settlement-secondary" type="button" onClick={() => void switchNetwork()}>Switch to configured chain {config.chainId}</button>}
      {config && account && networkMatches && <div className="private-settlement-wallet-meta"><span>tBTC balance <b>{walletAmounts ? formatUnitsExact(walletAmounts.base, config.baseDecimals) : "Reading…"}</b></span><span>tUSDC balance <b>{walletAmounts ? formatUnitsExact(walletAmounts.quote, config.quoteDecimals) : "Reading…"}</b></span><span>V2 contract <b>{short(config.settlementContract)}</b></span></div>}
    </section>

    <div className="private-settlement-step-grid">
      <section className="private-settlement-panel">
        <p className="eyebrow">STEP 2 · SIGN AN INTENT</p><h2>Add this wallet's order</h2>
        <p className="private-settlement-subtle">Amounts are exact token units: tBTC has 8 decimals, tUSDC has 6. No JavaScript floating point is used for token amounts.</p>
        <div className="private-settlement-example-row"><button type="button" className="private-settlement-link" onClick={() => loadExample("buyerA")}>Load buyer example A</button><button type="button" className="private-settlement-link" onClick={() => loadExample("buyerB")}>Buyer example B</button><button type="button" className="private-settlement-link" onClick={() => loadExample("seller")}>Seller example</button></div>
        <div className="private-settlement-form">
          <label>Direction<select value={side} onChange={(event) => setSide(event.target.value as "BUY" | "SELL")}><option value="BUY">BUY tBTC using tUSDC</option><option value="SELL">SELL tBTC for tUSDC</option></select></label>
          <label>Original tBTC quantity<input value={quantity} onChange={(event) => setQuantity(event.target.value)} inputMode="decimal" /></label>
          <label>Limit price (tUSDC / tBTC)<input value={limitPrice} onChange={(event) => setLimitPrice(event.target.value)} inputMode="decimal" /></label>
          <label>Maximum pay ({side === "BUY" ? "tUSDC" : "tBTC"})<input value={maxPay} onChange={(event) => setMaxPay(event.target.value)} inputMode="decimal" /></label>
          <label>Minimum receive ({side === "BUY" ? "tBTC" : "tUSDC"})<input value={minReceive} onChange={(event) => setMinReceive(event.target.value)} inputMode="decimal" /></label>
          <label className="private-settlement-proof-label">Real EZKL proof JSON<input type="file" accept=".json,application/json" onChange={(event) => void handleProof(event.target.files?.[0])} /><small>{proofName || "Generate with scripts/generate-private-settlement-proof.py; proof bytes are sent to the Flask worker for real verification."}</small></label>
        </div>
        <button type="button" disabled={!account || !networkMatches || !proofHex || busy !== "" || Boolean(batchId)} onClick={() => void stageIntent()}>{busy === "intent" ? "Waiting for MetaMask…" : "Review and sign IntentV2"}</button>
        <div className="private-settlement-privacy-note">The page displays the connected wallet's own order. Draft proofs stay in memory until submitted; they are not saved to browser storage. The local Flask API has no user login, so keep this demo service on localhost.</div>
      </section>

      <section className="private-settlement-panel">
        <p className="eyebrow">STEP 3 · VERIFY AND MATCH</p><h2>Three participant batch</h2>
        <div className="private-settlement-counts"><span><b>{drafts.length}</b> signed intents staged</span><span><b>{sideCounts.buys}</b> BUY</span><span><b>{sideCounts.sells}</b> SELL</span></div>
        <p className="private-settlement-subtle">A batch needs at least two BUY wallets and one SELL wallet. This page shows your own intent and signed participant counts; the local Flask API is unauthenticated and must not be exposed as a public service.</p>
        <button type="button" disabled={drafts.length < 3 || sideCounts.buys < 2 || sideCounts.sells < 1 || busy !== "" || Boolean(batchId)} onClick={() => void prepareBatch()}>{busy === "prepare" ? "Verifying real proofs and matching…" : "Submit signed intents for proof verification"}</button>
        {requestKey && <div className="private-settlement-state-row"><span>Prepare request</span><b>{requestState || "PENDING"}</b><small>{short(requestKey)}</small></div>}
        <p className="private-settlement-subtle">The page submits each wallet's real proof to Flask. Flask verifies against its configured artifact, checks intent signatures and policy separately, and computes the fills. No fixture or mock success path is used.</p>
      </section>
    </div>

    {batchId && <>
      <section className="private-settlement-panel">
        <p className="eyebrow">STEP 4 · REVIEW AND AUTHORIZE YOUR ALLOCATION</p><h2>Frozen batch <code>{short(batchId)}</code></h2>
        <div className="private-settlement-batch-top"><div><span>Batch hash</span><code>{batchHash}</code></div><div><span>Batch state</span><b className={`private-settlement-state state-${batchStatus?.status.toLowerCase()}`}>{batchStatus?.status || "Loading…"}</b></div></div>
        <div className="private-settlement-sign-progress"><strong>{batchStatus?.signedCount ?? 0} / {batchStatus?.requiredSignatureCount ?? 3} allocation signatures</strong><span>Only counts are shared; participant intent details remain private to each allocation endpoint.</span></div>
        {ownAllocation && <div className="private-settlement-allocation">
          <div className="private-settlement-allocation-heading"><div><span className="private-settlement-role">YOUR {ownAllocation.privateAllocation.side}</span><h3>Review exact batch fills</h3></div><code>{short(ownAllocation.privateAllocation.intentId)}</code></div>
          <div className="private-settlement-allocation-grid">
            <div><span>Original order</span><b>{formatUnitsExact(ownAllocation.privateAllocation.originalQuantityBaseAtoms, config?.baseDecimals ?? 8)} tBTC</b></div>
            <div><span>Filled</span><b>{formatUnitsExact(ownAllocation.privateAllocation.filledQuantityBaseAtoms, config?.baseDecimals ?? 8)} tBTC</b></div>
            <div><span>Unfilled</span><b>{formatUnitsExact(ownAllocation.privateAllocation.unfilledQuantityBaseAtoms, config?.baseDecimals ?? 8)} tBTC</b></div>
            <div><span>Your limit</span><b>{formatPrice(ownAllocation.privateAllocation.limitPriceQuoteAtomsPerBaseAtom, config?.quoteDecimals ?? 6, config?.baseDecimals ?? 8)} tUSDC / tBTC</b></div>
            <div><span>Uniform clearing price</span><b>{formatPrice(ownAllocation.privateAllocation.clearingPriceQuoteAtomsPerBaseAtom, config?.quoteDecimals ?? 6, config?.baseDecimals ?? 8)} tUSDC / tBTC</b></div>
            <div><span>Actual pay</span><b>{formatUnitsExact(ownDebit, payDecimals ?? 6)} {ownAllocation.privateAllocation.side === "BUY" ? "tUSDC" : "tBTC"}</b></div>
            <div><span>Maximum pay</span><b>{formatUnitsExact(ownAllocation.privateAllocation.maxPayAtoms, payDecimals ?? 6)} {ownAllocation.privateAllocation.side === "BUY" ? "tUSDC" : "tBTC"}</b></div>
            <div><span>Actual receive</span><b>{formatUnitsExact(ownCredit, actualReceiveDecimals)} {actualReceiveToken}</b></div>
            <div><span>Minimum receive</span><b>{formatUnitsExact(ownAllocation.privateAllocation.minReceiveAtoms, actualReceiveDecimals)} {actualReceiveToken}</b></div>
          </div>
          <div className="private-settlement-fill-list">{ownAllocation.privateAllocation.fills.map((fill, index) => <span key={`${fill.quantityBaseAtoms}-${index}`}>Fill {index + 1}: {formatUnitsExact(fill.quantityBaseAtoms, 8)} tBTC × {formatPrice(fill.priceQuoteAtomsPerBaseAtom, 6, 8)} = {formatUnitsExact(fill.quoteAmountAtoms, 6)} tUSDC</span>)}</div>
          <div className="private-settlement-consent">Signing below authorizes these exact batch fills, debits, credits, nonce and deadline. It is separate from the IntentV2 signature and from any token allowance or settlement transaction.</div>
          {ownAllocation.signature ? <div className="private-settlement-success-note">This wallet's allocation signature is stored by Flask.</div> : <div className="private-settlement-actions"><button type="button" disabled={!networkMatches || ownAllocation.status !== "AWAITING_USER_SIGNATURES" || busy !== ""} onClick={() => void signAllocation()}>{busy === "allocation" ? "Waiting for MetaMask…" : "Sign frozen allocation with MetaMask"}</button><button type="button" className="private-settlement-danger" disabled={!networkMatches || ownAllocation.status !== "AWAITING_USER_SIGNATURES" || busy !== ""} onClick={() => void cancelOffchain()}>Decline this batch</button></div>}
        </div>}
        {!ownAllocation && account && <p className="private-settlement-subtle">This connected account has no allocation in the current batch. Switch MetaMask to a participant account to review its private allocation.</p>}
      </section>

      {ownAllocation && <section className="private-settlement-panel">
        <p className="eyebrow">STEP 5 · TOKEN ALLOWANCE</p><h2>Approve the exact token debit</h2>
        <div className="private-settlement-separation"><div><strong>1 · Approve token use</strong><span>ERC‑20 allowance to the V2 contract, up to this allocation's spend.</span></div><div><strong>2 · Sign allocation</strong><span>EIP‑712 authorization of your exact fills and amounts.</span></div><div><strong>3 · Submit settlement</strong><span>One `settleBatch` transaction after every user's signatures.</span></div></div>
        <div className="private-settlement-funding"><span>{ownAllocation.privateAllocation.side === "BUY" ? "tUSDC" : "tBTC"} required</span><b>{formatUnitsExact(ownDebit, payDecimals ?? 6)} · balance {walletAmounts ? formatUnitsExact(currentBalance, payDecimals ?? 6) : "reading"} · allowance {walletAmounts ? formatUnitsExact(currentAllowance, payDecimals ?? 6) : "reading"}</b></div>
        <button type="button" disabled={!networkMatches || !ownAllocation.signature || busy !== "" || fundingReady || currentBalance < payAtoms} onClick={() => void approveTokens()}>{busy === "approve" ? "Waiting for token transaction…" : fundingReady ? "Required allowance confirmed" : "Approve exact debit in MetaMask"}</button>
        {currentBalance < payAtoms && <p className="private-settlement-error">Insufficient token balance for this allocation. Add test tokens before settlement.</p>}
      </section>}

      <section className="private-settlement-panel">
        <p className="eyebrow">STEP 6 · ONCHAIN SETTLEMENT</p><h2>Submit the frozen batch</h2>
        <p className="private-settlement-subtle">V2 `settleBatch` is permissionless. This button asks the connected participant's MetaMask to send the server-recomputed calldata. Flask then verifies that transaction input matches the frozen batch and tracks its receipt. No service/operator key signs for the wallet.</p>
        {!localDemo && <div className="private-settlement-warning inline"><strong>Wallet submission is enabled on the configured chain.</strong><span>Review the chain and destination carefully in MetaMask.</span></div>}
        {localDemo && <div className="private-settlement-warning inline"><strong>Local chain {config?.chainId} only.</strong><span>This is an explicit wallet transaction; the local-only Flask operator relay is not exposed by this page.</span></div>}
        <button type="button" disabled={!networkMatches || !["READY_TO_SUBMIT", "FAILED_ONCHAIN"].includes(batchStatus?.status ?? "") || !fundingReady || busy !== ""} onClick={() => void settle()}>{busy === "settle" ? "Waiting for MetaMask / receipt…" : batchStatus?.status === "FAILED_ONCHAIN" ? "Retry same frozen settleBatch in MetaMask" : "Review and submit settleBatch in MetaMask"}</button>
        {txHash && <div className="private-settlement-state-row"><span>Last wallet transaction</span><a href="#transaction" onClick={(event) => event.preventDefault()}>{txHash}</a><button type="button" className="private-settlement-link" onClick={() => void refreshBatch()}>Refresh status</button></div>}
        {batchStatus?.txHash && <div className="private-settlement-state-row"><span>Backend receipt transaction</span><code>{batchStatus.txHash}</code><b>{batchStatus.status}</b></div>}
        {batchStatus?.status === "EXPIRED" || batchStatus?.status === "CANCELLED" ? <p className="private-settlement-error">This batch is immutable and no longer submit-ready. Start a new batch with fresh intent/allocation signatures; this page will not replace its fills.</p> : null}
        {batchStatus?.errorCode && <p className="private-settlement-error">{batchStatus.errorCode}</p>}
        {batchStatus && ["CONFIRMED", "EXPIRED", "CANCELLED"].includes(batchStatus.status) && <button type="button" className="private-settlement-secondary" onClick={startNewBatch}>Start a new batch with fresh signatures</button>}
        <button type="button" className="private-settlement-secondary" onClick={() => void refreshHistory()}>Sync V2 events and refresh history</button>
      </section>

      <section className="private-settlement-panel">
        <p className="eyebrow">STEP 7 · RECEIPT AND HISTORY</p><h2>Chain confirmed results</h2>
        <div className="private-settlement-state-row"><span>Batch status</span><b>{batchStatus?.status ?? "Waiting"}</b></div>
        <div className="private-settlement-state-row"><span>Receipt / block</span><b>{batchStatus?.receiptStatus === 1 ? `success · ${batchStatus.blockNumber ?? "indexing"}` : batchStatus?.receiptStatus === 0 ? "reverted" : "pending / not indexed"}</b></div>
        <div className="private-settlement-state-row"><span>Batch ID</span><code>{batchId}</code></div><div className="private-settlement-state-row"><span>Batch hash</span><code>{batchHash}</code></div>
        {batchStatus?.status === "CONFIRMED" && <div className="private-settlement-success-note">The Flask indexer observed the V2 `BatchSettled` event. Personal FillSettled history below comes from chain logs.</div>}
        <div className="private-settlement-history">{history.map((entry, index) => {
          const args = (entry.args ?? {}) as Record<string, unknown>;
          const fillSummary = entry.event === "FillSettled"
            ? `${formatUnitsExact(String(args.quantityBaseAtoms), 8)} tBTC ↔ ${formatUnitsExact(String(args.quoteAmountAtoms), 6)} tUSDC`
            : "Nonce or batch event";
          return <div key={`${String(entry.txHash)}-${String(entry.logIndex)}-${index}`}><b>{String(entry.event)}</b><code>{String(entry.txHash)}</code><span>{fillSummary} · block {String(entry.blockNumber)} · log {String(entry.logIndex)}</span></div>;
        })}{history.length === 0 && <p className="private-settlement-subtle">No indexed history for the connected wallet yet.</p>}</div>
      </section>
    </>}

    {(message || error) && <div role={error ? "alert" : "status"} className={error ? "private-settlement-error-banner" : "private-settlement-message"}>{error || message}<button type="button" className="private-settlement-link" onClick={() => { setError(""); setMessage(""); }}>Dismiss</button></div>}
  </main>;
}

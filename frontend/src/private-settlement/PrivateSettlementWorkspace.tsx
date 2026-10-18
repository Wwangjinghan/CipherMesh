import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { privateSettlementApi, type BatchStatus, type PrivateSettlementConfig, type UserAllocationPackage } from "./api";
import { parsePriceAtoms, parseUnitsExact } from "./amounts";
import { approvalConfirmationProblem, approveExact, requireWallet, tokenAllowance, tokenBalance, waitReceipt } from "./wallet";
import { AllocationReview } from "./components/AllocationReview";
import { BatchPreparationStatus } from "./components/BatchPreparationStatus";
import { IntentComposer } from "./components/IntentComposer";
import { ReceiptAndHistory } from "./components/ReceiptAndHistory";
import { SettlementSubmission } from "./components/SettlementSubmission";
import { TokenAllowance } from "./components/TokenAllowance";
import { TrustBoundaryNotice } from "./components/TrustBoundaryNotice";
import { WalletAndNetwork } from "./components/WalletAndNetwork";
import { WorkflowProgress } from "./components/WorkflowProgress";
import { shortValue, type DraftIntent, type WalletAmounts } from "./components/types";
import "./PrivateSettlementWorkspace.css";

const BUYER_A = { side: "BUY" as const, quantity: "6", limit: "66000", maxPay: "400000", minReceive: "4.5" };
const BUYER_B = { side: "BUY" as const, quantity: "4", limit: "65000", maxPay: "270000", minReceive: "3" };
const SELLER = { side: "SELL" as const, quantity: "8", limit: "64000", maxPay: "8", minReceive: "500000" };

function randomNonce(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return BigInt(`0x${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`).toString();
}

function atoms(value: string | number | bigint): bigint { return BigInt(value); }

type WalletTransaction = {
  hash: string;
  kind: "approval" | "settlement";
  account: string;
  chainId: bigint;
  settlementContract: string;
  to: string;
  receipt: "pending" | "success" | "reverted" | "invalid";
};

export function walletTransactionForContext(
  transaction: WalletTransaction | null,
  account: string,
  chainId: number | undefined,
  settlementContract: string | undefined,
): WalletTransaction | null {
  if (!transaction || !account || chainId === undefined || !settlementContract) return null;
  return transaction.account.toLowerCase() === account.toLowerCase()
    && transaction.chainId === BigInt(chainId)
    && transaction.settlementContract.toLowerCase() === settlementContract.toLowerCase()
    ? transaction : null;
}

export function hasSuccessfulSettlementToIndex(
  batchStatus: BatchStatus | null,
  transaction: WalletTransaction | null,
): boolean {
  return batchStatus?.receiptStatus === 1
    || Boolean(transaction?.kind === "settlement" && transaction.receipt === "success");
}

function userError(error: unknown): string {
  if (error && typeof error === "object" && "code" in error && (error as { code: unknown }).code === 4001) return "You rejected the MetaMask request. No signature or transaction was submitted.";
  const detail = error instanceof Error ? error.message : "";
  if (/MetaMask was not found/i.test(detail)) return "MetaMask was not found. Install the extension, unlock it, then reconnect.";
  if (/AbortError|timed out/i.test(detail)) return "The backend request timed out. Query the recorded request or batch before retrying.";
  if (/Failed to fetch|NetworkError|BACKEND_ERROR/i.test(detail)) return "The local Flask service is unavailable. Start it, confirm the Vite proxy, then retry without changing the signed payload.";
  if (/PROOF|DECODE|ARTIFACT/i.test(detail)) return `Proof verification failed (${detail}). Upload a genuine proof generated for the configured artifact and matching order direction.`;
  if (/SIGNAL.*SIDE|SIDE.*SIGNAL/i.test(detail)) return "The verified signal does not satisfy the signed order direction policy. Create a new intent with matching evidence.";
  if (/BATCH_PERMIT_EXPIRED/i.test(detail)) return "The verifier permit expired. Existing token approvals remain onchain, but the permit and frozen allocation signatures cannot be reused. Start a fresh proposal.";
  if (/BATCH_EXPIRED/i.test(detail)) return "The frozen batch expired. Existing token approvals remain onchain, but the intent, allocation and permit cannot be reused. Start a fresh proposal.";
  if (/INTENT.*EXPIRED|DEADLINE/i.test(detail)) return "The intent or authorization expired. Create and sign a fresh intent; the old signed payload cannot be extended.";
  if (/NONCE.*CANCEL|NONCE.*USED|REPLAY/i.test(detail)) return "This nonce is cancelled or already used. Create a fresh intent or allocation with a new nonce.";
  if (/RPC|CHAIN_CONFIG|PAIR_CONFIG/i.test(detail)) return `The configured chain or RPC is unavailable (${detail}). Check the local EVM/Flask configuration and selected MetaMask network.`;
  return detail || "The wallet or backend request failed. Review the current stage and retry only the same safe action.";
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
  const [walletAmounts, setWalletAmounts] = useState<WalletAmounts | null>(null);
  const [drafts, setDrafts] = useState<DraftIntent[]>([]);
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
  const [lastWalletTransaction, setLastWalletTransaction] = useState<WalletTransaction | null>(null);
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

  const refreshFunds = useCallback(async (): Promise<WalletAmounts | null> => {
    if (!config || !account || !networkMatches) { setWalletAmounts(null); return null; }
    try {
      const [base, quote, baseAllowance, quoteAllowance] = await Promise.all([
        tokenBalance(config.baseToken, account), tokenBalance(config.quoteToken, account),
        tokenAllowance(config.baseToken, account, config.settlementContract),
        tokenAllowance(config.quoteToken, account, config.settlementContract),
      ]);
      const next = { base, quote, baseAllowance, quoteAllowance };
      setWalletAmounts(next);
      return next;
    } catch (cause) { setError(userError(cause)); return null; }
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
        setOwnAllocation(null); setWalletAmounts(null); setHistory([]); setLastWalletTransaction(null);
        setMessage("Wallet changed. The prior wallet's local signing prompt and transaction display were cleared.");
      }
      lastAccount.current = next;
      setAccount(next);
    };
    const chainChanged = (...args: unknown[]) => {
      const next = args[0];
      if (typeof next === "string") { setChainId(BigInt(next)); setOwnAllocation(null); setWalletAmounts(null); setLastWalletTransaction(null); }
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

  useEffect(() => { setLastWalletTransaction(null); }, [config?.chainId, config?.settlementContract]);

  const connectWallet = async () => {
    setError("");
    try {
      const result = await requireWallet().request({ method: "eth_requestAccounts" });
      const chain = await requireWallet().request({ method: "eth_chainId" });
      if (Array.isArray(result) && typeof result[0] === "string") {
        if (lastAccount.current && lastAccount.current.toLowerCase() !== result[0].toLowerCase()) {
          setOwnAllocation(null); setWalletAmounts(null); setHistory([]); setLastWalletTransaction(null);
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
      const packageData = await privateSettlementApi.intentTypedData({
        owner: account, side, quantityBaseAtoms: quantityAtoms.toString(),
        limitPriceQuoteAtomsPerBaseAtom: priceAtoms.toString(), maxPayAtoms: payAtoms.toString(),
        minReceiveAtoms: receiveAtoms.toString(), nonce: randomNonce(),
      });
      const signature = await signTypedData(account, packageData.typedData);
      setDrafts((old) => [...old, { intent: packageData.intent, signature, proofHex, side }]);
      setProofHex(""); setProofName("");
      setMessage(`${side} intent signed by ${shortValue(account)}. Keep this page open while the other wallets add their orders.`);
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
    if (!hasSuccessfulSettlementToIndex(batchStatus, lastWalletTransaction)) {
      setMessage("No successful settlement transaction to index.");
      return;
    }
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
      const transaction: WalletTransaction = {
        hash, kind: "approval", account, chainId: BigInt(config.chainId),
        settlementContract: config.settlementContract, to: payToken, receipt: "pending",
      };
      setLastWalletTransaction(transaction);
      setMessage(`MetaMask submitted token approval ${shortValue(hash)}. Waiting for the token receipt.`);
      const receipt = await waitReceipt(hash);
      const chain = await requireWallet().request({ method: "eth_chainId" });
      const refreshed = await refreshFunds();
      const refreshedAllowance = ownAllocation.privateAllocation.side === "BUY" ? refreshed?.quoteAllowance : refreshed?.baseAllowance;
      const confirmationProblem = approvalConfirmationProblem(
        receipt, payToken, account,
        typeof chain === "string" ? BigInt(chain) : -1n,
        BigInt(config.chainId), refreshedAllowance ?? -1n, payAtoms,
      );
      if (confirmationProblem) {
        if (confirmationProblem === "TOKEN_APPROVAL_REVERTED") {
          setLastWalletTransaction({ ...transaction, receipt: "reverted" });
          throw new Error("Token approval receipt status is 0 (reverted). No allowance was confirmed and no settlement was attempted.");
        }
        setLastWalletTransaction({ ...transaction, receipt: "invalid" });
        if (confirmationProblem === "TOKEN_APPROVAL_WRONG_CHAIN") throw new Error("Token approval receipt was found, but MetaMask is now on a different chain. Reconnect the configured chain and re-read allowance.");
        if (confirmationProblem === "TOKEN_APPROVAL_WRONG_TOKEN") throw new Error("Token approval receipt targets a different ERC-20 contract. The required allowance is not confirmed.");
        if (confirmationProblem === "TOKEN_APPROVAL_WRONG_ACCOUNT") throw new Error("Token approval receipt belongs to a different wallet account. The current participant allowance is not confirmed.");
        throw new Error("Token approval receipt succeeded, but the onchain allowance is still below the required amount. Check the token, account and settlement contract before retrying.");
      }
      setLastWalletTransaction({ ...transaction, receipt: "success" });
      setMessage("Token allowance confirmed after a successful receipt and a fresh onchain allowance read. This did not sign the allocation or settle the batch.");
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
      const localTransaction: WalletTransaction = {
        hash, kind: "settlement", account, chainId: BigInt(config.chainId),
        settlementContract: config.settlementContract, to: transaction.to, receipt: "pending",
      };
      setTxHash(hash); setLastWalletTransaction(localTransaction);
      setMessage(`Settlement transaction ${shortValue(hash)} submitted. Waiting for its receipt; this is not yet confirmation.`);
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
        setLastWalletTransaction({ ...localTransaction, receipt: "reverted" });
        await refreshBatch();
        throw new Error("Settlement transaction reverted. The frozen batch remains unchanged; review the error, allowance and expiry before retrying.");
      }
      setLastWalletTransaction({ ...localTransaction, receipt: "success" });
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
    setRequestKey(""); setRequestState(""); setTxHash(""); setLastWalletTransaction(null); sessionStorage.removeItem("ciphermesh-private-settlement-v2-batch");
    setMessage("Started a new proposal. Add fresh signed intents and proof files; the prior chain history remains queryable.");
  };

  const ownDebit = ownAllocation ? atoms(ownAllocation.allocation.baseDebitAtoms as string | number) + atoms(ownAllocation.allocation.quoteDebitAtoms as string | number) : 0n;
  const ownCredit = ownAllocation ? atoms(ownAllocation.allocation.baseCreditAtoms as string | number) + atoms(ownAllocation.allocation.quoteCreditAtoms as string | number) : 0n;
  const actualReceiveToken = ownAllocation?.privateAllocation.side === "BUY" ? "tBTC" : "tUSDC";
  const actualReceiveDecimals = ownAllocation?.privateAllocation.side === "BUY" ? config?.baseDecimals ?? 8 : config?.quoteDecimals ?? 6;
  const currentDraft = drafts.find((draft) => draft.intent.owner.toLowerCase() === account.toLowerCase());
  const participantRole = ownAllocation?.privateAllocation.side ?? currentDraft?.side ?? "Not assigned";
  const participantMatch = ownAllocation ? "Verified batch participant" : currentDraft ? "Signed intent staged" : "Not yet registered";
  const visibleWalletTransaction = walletTransactionForContext(
    lastWalletTransaction, account, config?.chainId, config?.settlementContract,
  );

  return <main className="private-settlement-page">
    <header className="page-header"><div><p className="eyebrow">Private Batch Settlement · Atomic DvP</p><h1>Private negotiation and settlement</h1><p>Participants sign private trading intents. A trusted verifier service checks EZKL evidence and application policies, eligible intents are matched in a batch, each participant approves the exact personal allocation, and the final token exchange settles atomically onchain.</p></div><span className="private-settlement-pill">TEST ASSETS</span></header>
    <TrustBoundaryNotice />
    <WorkflowProgress account={account} hasSignedDraft={Boolean(currentDraft) || Boolean(batchId)} requestState={requestState} batchId={batchId} allocation={ownAllocation} fundingReady={fundingReady} batchStatus={batchStatus} txHash={txHash} />
    <WalletAndNetwork config={config} account={account} chainId={chainId} networkMatches={networkMatches} role={participantRole} participantMatch={participantMatch} walletAmounts={walletAmounts} onConnect={() => void connectWallet()} onSwitchNetwork={() => void switchNetwork()} />

    <div className="private-settlement-step-grid">
      <IntentComposer account={account} networkMatches={networkMatches} side={side} quantity={quantity} limitPrice={limitPrice} maxPay={maxPay} minReceive={minReceive} proofName={proofName} proofReady={Boolean(proofHex)} busy={busy} batchExists={Boolean(batchId)} onSide={setSide} onQuantity={setQuantity} onLimitPrice={setLimitPrice} onMaxPay={setMaxPay} onMinReceive={setMinReceive} onProof={(file) => void handleProof(file)} onExample={loadExample} onSign={() => void stageIntent()} />
      <BatchPreparationStatus draftCount={drafts.length} sideCounts={sideCounts} requestKey={requestKey} requestState={requestState} busy={busy} batchExists={Boolean(batchId)} onPrepare={() => void prepareBatch()} />
    </div>

    {batchId && <>
      <AllocationReview batchId={batchId} batchHash={batchHash} batchStatus={batchStatus} allocation={ownAllocation} account={account} config={config} busy={busy} networkMatches={networkMatches} ownDebit={ownDebit} ownCredit={ownCredit} payDecimals={payDecimals ?? 6} receiveDecimals={actualReceiveDecimals} receiveToken={actualReceiveToken} onSign={() => void signAllocation()} onDecline={() => void cancelOffchain()} />
      {ownAllocation && <TokenAllowance side={ownAllocation.privateAllocation.side} ownDebit={ownDebit} payDecimals={payDecimals ?? 6} balance={currentBalance} allowance={currentAllowance} amountsLoaded={Boolean(walletAmounts)} allocationSigned={Boolean(ownAllocation.signature)} networkMatches={networkMatches} fundingReady={fundingReady} approvalConfirmed={Boolean(visibleWalletTransaction?.kind === "approval" && visibleWalletTransaction.receipt === "success" && fundingReady)} busy={busy} onApprove={() => void approveTokens()} />}
      <SettlementSubmission localDemo={localDemo} configuredChainId={config?.chainId} account={account} networkMatches={networkMatches} fundingReady={fundingReady} participant={Boolean(ownAllocation)} batchId={batchId} batchHash={batchHash} batchStatus={batchStatus} walletTransaction={visibleWalletTransaction} busy={busy} onSettle={() => void settle()} onRefresh={() => void refreshBatch()} onHistory={() => void refreshHistory()} onStartNew={startNewBatch} />
      <ReceiptAndHistory batchId={batchId} batchHash={batchHash} batchStatus={batchStatus} history={history} />
    </>}

    {(message || error) && <div role={error ? "alert" : "status"} className={error ? "private-settlement-error-banner" : "private-settlement-message"}>{error || message}<button type="button" className="private-settlement-link" onClick={() => { setError(""); setMessage(""); }}>Dismiss</button></div>}
  </main>;
}

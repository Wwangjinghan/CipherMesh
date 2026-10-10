import { useEffect, useState } from "react";

import { navigate } from "../../app/router";
import { privateSettlementApi, type BatchStatus, type PrivateSettlementConfig, type UserAllocationPackage } from "../api";
import { shortValue } from "./types";

type SavedBatch = { batchId: string; batchHash: string; txHash?: string };

function readSavedBatch(): SavedBatch | null {
  try {
    const raw = sessionStorage.getItem("ciphermesh-private-settlement-v2-batch");
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<SavedBatch>;
    return value.batchId && value.batchHash ? { batchId: value.batchId, batchHash: value.batchHash, txHash: value.txHash } : null;
  } catch {
    return null;
  }
}

function networkName(chainId: bigint | null): string {
  if (chainId === null) return "Not available";
  if (chainId === 31337n) return "CipherMesh Local Test EVM";
  if (chainId === 11155111n) return "Sepolia";
  return `Chain ${chainId}`;
}

function nextAction(account: string, config: PrivateSettlementConfig | null, chainId: bigint | null, batch: BatchStatus | null, allocation: UserAllocationPackage | null): string {
  if (!account) return "Connect MetaMask in the private negotiation workspace";
  if (config && chainId !== BigInt(config.chainId)) return `Switch MetaMask to chain ${config.chainId}`;
  if (!batch) return "Create and sign a private intent";
  if (["EXPIRED", "CANCELLED"].includes(batch.status)) return "Start a new negotiation with fresh signatures";
  if (batch.status === "AWAITING_USER_SIGNATURES") return allocation?.signature ? "Wait for the remaining allocation signatures" : "Review and sign your AllocationV2";
  if (batch.status === "READY_TO_SUBMIT") return "Check exact allowance and submit atomic settlement";
  if (batch.status === "SUBMITTED") return "Wait for the chain receipt and event indexer";
  if (batch.status === "FAILED_ONCHAIN") return "Review balance, allowance and expiry, then retry unchanged calldata";
  if (batch.status === "CONFIRMED") return "Review personal fills, receipt and chain history";
  return "Open the workspace to continue the recorded batch state";
}

export function SettlementOverview() {
  const [account, setAccount] = useState("");
  const [chainId, setChainId] = useState<bigint | null>(null);
  const [config, setConfig] = useState<PrivateSettlementConfig | null>(null);
  const [saved] = useState(readSavedBatch);
  const [batch, setBatch] = useState<BatchStatus | null>(null);
  const [allocation, setAllocation] = useState<UserAllocationPackage | null>(null);
  const [history, setHistory] = useState<Array<Record<string, unknown>>>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const provider = window.ethereum;
        const accounts = provider ? await provider.request({ method: "eth_accounts" }) : [];
        const currentAccount = Array.isArray(accounts) && typeof accounts[0] === "string" ? accounts[0] : "";
        const rawChain = provider ? await provider.request({ method: "eth_chainId" }) : null;
        const currentChain = typeof rawChain === "string" ? BigInt(rawChain) : null;
        if (!alive) return;
        setAccount(currentAccount);
        setChainId(currentChain);
        if (!currentAccount && !saved) return;

        const currentConfig = await privateSettlementApi.config();
        if (!alive) return;
        setConfig(currentConfig);
        if (saved) {
          const currentBatch = await privateSettlementApi.status(saved.batchId);
          if (!alive) return;
          setBatch(currentBatch);
          if (currentAccount && !["EXPIRED", "CANCELLED"].includes(currentBatch.status)) {
            try { setAllocation(await privateSettlementApi.allocation(saved.batchId, currentAccount)); }
            catch { setAllocation(null); }
          }
        }
        if (currentAccount) setHistory((await privateSettlementApi.history(currentAccount)).events);
      } catch (cause) {
        if (alive) setError(cause instanceof Error ? cause.message : "Private settlement summary is unavailable.");
      }
    };
    void load();
    return () => { alive = false; };
  }, [saved]);

  const recent = history[0];
  const knownTx = batch?.txHash || saved?.txHash || (recent?.txHash ? String(recent.txHash) : "");
  return <section className="panel private-overview" aria-labelledby="private-overview-title">
    <div className="section-title"><div><p className="eyebrow">PRIMARY PRODUCT FLOW</p><h2 id="private-overview-title">Private negotiation status</h2></div><span>Browser, wallet, Flask and indexed-chain sources</span></div>
    <div className="mode-grid">
      <div className="key-value"><span>Environment</span><strong>{config?.environment ?? "Research/testnet prototype"}</strong></div>
      <div className="key-value"><span>Wallet</span><strong>{account ? shortValue(account) : "Not connected"}</strong></div>
      <div className="key-value"><span>Network</span><strong>{networkName(chainId)}{config ? ` · expected ${config.chainId}` : ""}</strong></div>
      <div className="key-value"><span>Resumable batch</span><strong>{saved ? shortValue(saved.batchId) : "None in this browser session"}</strong></div>
      <div className="key-value"><span>Batch status</span><strong>{batch?.status ?? (saved ? "Loading or unavailable" : "No active batch")}</strong></div>
      <div className="key-value"><span>Your next action</span><strong>{nextAction(account, config, chainId, batch, allocation)}</strong></div>
      <div className="key-value"><span>Recent settlement transaction</span><strong>{knownTx ? shortValue(knownTx) : "No known transaction"}</strong></div>
      <div className="key-value"><span>Indexed personal history</span><strong>{history.length ? `${history.length} event records · latest ${String(recent?.event ?? "event")}` : "No queried history"}</strong></div>
    </div>
    {error && <p className="form-error">Summary source unavailable: {error}. Open the workspace to reconnect or retry.</p>}
    <div className="private-overview-trust"><strong>Experimental verification boundary</strong><span>UNSAFE artifact · offchain EZKL verification · trusted verifier service · the settlement contract does not verify EZKL directly.</span></div>
    <button type="button" onClick={() => navigate("/private-negotiation")}>{saved ? "Resume private negotiation" : "Create private negotiation"}</button>
  </section>;
}

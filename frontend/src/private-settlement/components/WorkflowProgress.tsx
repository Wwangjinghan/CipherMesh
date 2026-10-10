import type { BatchStatus, UserAllocationPackage } from "../api";

type ProgressState = "BLOCKED" | "READY" | "PENDING" | "COMPLETE" | "FAILED";

export function WorkflowProgress({ account, hasSignedDraft, requestState, batchId, allocation, fundingReady, batchStatus, txHash }: {
  account: string;
  hasSignedDraft: boolean;
  requestState: string;
  batchId: string;
  allocation: UserAllocationPackage | null;
  fundingReady: boolean;
  batchStatus: BatchStatus | null;
  txHash: string;
}) {
  const terminal = batchStatus?.status;
  const rejected = requestState.includes("REJECTED");
  const stages: Array<{ label: string; state: ProgressState; action: string; wallet: string }> = [
    { label: "Draft intent", state: account ? "READY" : "BLOCKED", action: account ? "Enter exact terms and upload proof" : "Connect MetaMask", wallet: "No signature" },
    { label: "Intent signed", state: hasSignedDraft || Boolean(batchId) ? "COMPLETE" : "PENDING", action: "Review and sign IntentV2", wallet: "MetaMask signature" },
    { label: "Proof verification", state: batchId ? "COMPLETE" : rejected ? "FAILED" : requestState ? "PENDING" : "BLOCKED", action: rejected ? "Upload a valid proof or correct the intent" : "Submit three signed intents", wallet: "No wallet prompt" },
    { label: "Batch preparation", state: batchId ? "COMPLETE" : requestState ? "PENDING" : "BLOCKED", action: "Wait for checks and integer matching", wallet: "No wallet prompt" },
    { label: "Allocation review", state: allocation ? "READY" : batchId ? "PENDING" : "BLOCKED", action: allocation ? "Review personal fills and limits" : "Select a participant wallet", wallet: "No signature" },
    { label: "Allocation signed", state: allocation?.signature ? "COMPLETE" : allocation ? "PENDING" : "BLOCKED", action: "Sign the frozen AllocationV2", wallet: "MetaMask signature" },
    { label: "Token allowance", state: fundingReady ? "COMPLETE" : allocation?.signature ? "PENDING" : "BLOCKED", action: "Approve the exact debit", wallet: "MetaMask transaction" },
    { label: "Settlement ready", state: terminal === "READY_TO_SUBMIT" || terminal === "FAILED_ONCHAIN" ? "READY" : terminal === "EXPIRED" || terminal === "CANCELLED" ? "FAILED" : "BLOCKED", action: terminal === "EXPIRED" || terminal === "CANCELLED" ? "Start a new negotiation" : "Wait for all signatures and funding", wallet: "No prompt" },
    { label: "Transaction submitted", state: txHash || batchStatus?.txHash ? "COMPLETE" : "BLOCKED", action: "Submit settleBatch or refresh receipt", wallet: "MetaMask transaction" },
    { label: "Confirmed / failed", state: terminal === "CONFIRMED" ? "COMPLETE" : terminal === "FAILED_ONCHAIN" || terminal === "EXPIRED" || terminal === "CANCELLED" ? "FAILED" : "PENDING", action: terminal === "CONFIRMED" ? "Review events and balances" : "Wait, retry safely, or start again", wallet: "No prompt" },
  ];
  return <section className="private-settlement-panel private-settlement-progress" aria-label="Private settlement workflow status">
    <div><p className="eyebrow">CURRENT WORKFLOW</p><h2>Authorization and settlement stages</h2><p className="private-settlement-subtle">Statuses come from wallet state, the current browser session, Flask lifecycle records and indexed chain receipts.</p></div>
    <ol>{stages.map((stage) => <li key={stage.label}><span className={`private-settlement-state state-${stage.state.toLowerCase()}`}>{stage.state}</span><strong>{stage.label}</strong><small>{stage.action}</small><em>{stage.wallet}</em></li>)}</ol>
  </section>;
}

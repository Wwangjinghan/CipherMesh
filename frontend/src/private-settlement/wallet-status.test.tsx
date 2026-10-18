import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { hasSuccessfulSettlementToIndex, walletTransactionForContext } from "./PrivateSettlementWorkspace";
import { SettlementSubmission } from "./components/SettlementSubmission";
import { approvalConfirmationProblem, approveExact, type WalletProvider, type WalletReceipt } from "./wallet";

const seller = "0x1000000000000000000000000000000000000001";
const buyer = "0x2000000000000000000000000000000000000002";
const token = "0x3000000000000000000000000000000000000003";
const settlement = "0x4000000000000000000000000000000000000004";
const hash = `0x${"11".repeat(32)}`;
const receipt: WalletReceipt = { status: 1n, blockNumber: 10n, to: token, from: seller, transactionHash: hash };

describe("private settlement wallet transaction safety", () => {
  it("encodes the settlement contract as ERC-20 approval spender", async () => {
    const request = vi.fn(async (args: { method: string; params?: unknown[] | Record<string, unknown> }) => {
      void args;
      return hash;
    });
    Object.defineProperty(window, "ethereum", { configurable: true, value: { request } satisfies WalletProvider });
    await approveExact(token, settlement, seller, 25n);
    const sent = request.mock.calls[0][0] as { params: Array<{ data: string }> };
    expect(sent.params[0].data.slice(10, 74)).toBe(settlement.slice(2).toLowerCase().padStart(64, "0"));
  });

  it("requires a successful matching receipt and a fresh sufficient allowance", () => {
    expect(approvalConfirmationProblem({ ...receipt, status: 0n }, token, seller, 31337n, 31337n, 25n, 25n)).toBe("TOKEN_APPROVAL_REVERTED");
    expect(approvalConfirmationProblem(receipt, token, seller, 31337n, 31337n, 0n, 25n)).toBe("TOKEN_APPROVAL_ALLOWANCE_INSUFFICIENT");
    expect(approvalConfirmationProblem(receipt, token, seller, 31337n, 31337n, 25n, 25n)).toBeNull();
    expect(approvalConfirmationProblem(receipt, token, seller, 1n, 31337n, 25n, 25n)).toBe("TOKEN_APPROVAL_WRONG_CHAIN");
    expect(approvalConfirmationProblem({ ...receipt, to: buyer }, token, seller, 31337n, 31337n, 25n, 25n)).toBe("TOKEN_APPROVAL_WRONG_TOKEN");
    expect(approvalConfirmationProblem({ ...receipt, from: buyer }, token, seller, 31337n, 31337n, 25n, 25n)).toBe("TOKEN_APPROVAL_WRONG_ACCOUNT");
  });

  it("does not show Seller's last transaction after switching to Buyer A", () => {
    const transaction = { hash, kind: "approval" as const, account: seller, chainId: 31337n, settlementContract: settlement, to: token, receipt: "success" as const };
    expect(walletTransactionForContext(transaction, seller, 31337, settlement)).toEqual(transaction);
    expect(walletTransactionForContext(transaction, buyer, 31337, settlement)).toBeNull();
  });

  it("does not index a broadcast settlement until a successful receipt exists", () => {
    const pending = { hash, kind: "settlement" as const, account: seller, chainId: 31337n, settlementContract: settlement, to: settlement, receipt: "pending" as const };
    expect(hasSuccessfulSettlementToIndex(null, pending)).toBe(false);
    expect(hasSuccessfulSettlementToIndex(null, { ...pending, receipt: "success" })).toBe(true);
  });

  it("renders concrete settleBatch disabled reasons and expired approval guidance", () => {
    render(<SettlementSubmission
      localDemo configuredChainId={31337} account={buyer} networkMatches={false} fundingReady={false} participant={false}
      batchId={hash} batchHash={hash} batchStatus={{ batchId: hash, batchHash: hash, status: "EXPIRED", errorCode: "BATCH_EXPIRED", batchDeadline: 1, permitDeadline: 2, signedCount: 2, requiredSignatureCount: 3, txHash: null, receiptStatus: null, blockNumber: null, events: [], historySource: "service" }}
      walletTransaction={null} busy="" onSettle={vi.fn()} onRefresh={vi.fn()} onHistory={vi.fn()} onStartNew={vi.fn()}
    />);
    expect(screen.getByText("wrong chain")).toBeInTheDocument();
    expect(screen.getByText("batch expired")).toBeInTheDocument();
    expect(screen.getByText("allocation signatures 2/3")).toBeInTheDocument();
    expect(screen.getByText("current wallet is not a participant")).toBeInTheDocument();
    expect(screen.getByText("frozen calldata unavailable")).toBeInTheDocument();
    expect(screen.getByText(/Existing ERC-20 approvals remain onchain/)).toBeInTheDocument();
  });
});

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PrivateSettlementWorkspace } from "./PrivateSettlementWorkspace";
import { formatUnitsExact, parsePriceAtoms, parseUnitsExact } from "./amounts";
import type { WalletProvider } from "./wallet";

const walletAddress = "0x1000000000000000000000000000000000000001";
const config = {
  chainId: 31337, settlementContract: "0x2000000000000000000000000000000000000002",
  baseToken: "0x3000000000000000000000000000000000000003",
  quoteToken: "0x4000000000000000000000000000000000000004",
  baseDecimals: 8, quoteDecimals: 6,
  pairId: `0x${"11".repeat(32)}`, intentPolicyHash: `0x${"22".repeat(32)}`,
  verifierEpoch: 1, unsafeEzklOptIn: true,
  chainTimestamp: 2_000_000_000, intentTtlSeconds: 7200, batchTtlSeconds: 7200, permitGraceSeconds: 300,
  environment: "research-testnet", proofVerification: "offchain-ezkl",
  artifactCheckMode: "UNSAFE", contractVerifiesEzkl: false,
  verifierTrustModel: "trusted-service",
};

describe("Private Settlement DApp wallet and exact amount display", () => {
  beforeEach(() => {
    sessionStorage.clear();
    Object.defineProperty(window, "ethereum", { configurable: true, value: undefined });
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  it("gives an actionable error when no injected MetaMask provider is available", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(config), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));

    render(<PrivateSettlementWorkspace />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect MetaMask" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/Install the extension, unlock it, then reconnect/i);
  });

  it("switches an injected wallet from the wrong network to the configured chain", async () => {
    const request = vi.fn(async ({ method }: { method: string }) => {
      if (method === "eth_accounts") return [walletAddress];
      if (method === "eth_chainId") return "0xaa36a7";
      if (method === "wallet_switchEthereumChain") return null;
      if (method === "eth_call") return `0x${"0".repeat(64)}`;
      throw new Error(`Unexpected wallet method ${method}`);
    });
    Object.defineProperty(window, "ethereum", {
      configurable: true,
      value: { request, on: vi.fn(), removeListener: vi.fn() } satisfies WalletProvider,
    });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(config), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));

    render(<PrivateSettlementWorkspace />);
    fireEvent.click(await screen.findByRole("button", { name: "Switch to configured chain 31337" }));

    expect(request).toHaveBeenCalledWith({
      method: "wallet_switchEthereumChain",
      params: [{ chainId: "0x7a69" }],
    });
    await waitFor(() => expect(screen.getByText(/CipherMesh Local Test EVM.*configured/)).toBeInTheDocument());
  });

  it("connects to the configured test chain through the injected wallet provider", async () => {
    const listeners: Record<string, (...args: unknown[]) => void> = {};
    const request = vi.fn(async ({ method }: { method: string }) => {
      if (method === "eth_accounts" || method === "eth_requestAccounts") return [walletAddress];
      if (method === "eth_chainId") return "0x7a69";
      if (method === "eth_call") return `0x${"0".repeat(64)}`;
      throw new Error(`Unexpected wallet method ${method}`);
    });
    const provider: WalletProvider = {
      request,
      on: (event, listener) => { listeners[event] = listener; },
      removeListener: vi.fn(),
    };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(config), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    Object.defineProperty(window, "ethereum", { configurable: true, value: provider });

    render(<PrivateSettlementWorkspace />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect MetaMask" }));

    expect((await screen.findAllByText(walletAddress)).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/31337/).length).toBeGreaterThan(0);
    expect(request).toHaveBeenCalledWith({ method: "eth_requestAccounts" });
    expect(listeners.accountsChanged).toBeTypeOf("function");
    await waitFor(() => expect(screen.getByText((_, element) => element?.tagName === "SPAN" && element.textContent === "tBTC balance 0")).toBeInTheDocument());
  });

  it("parses and formats token quantities without floating point", () => {
    expect(parseUnitsExact("309600", 6)).toBe(309_600_000_000n);
    expect(parsePriceAtoms("64500", 6, 8)).toBe(645n);
    expect(formatUnitsExact("516000000000", 6)).toBe("516000");
    expect(() => parseUnitsExact("0.0000001", 6)).toThrow(/decimal places/);
  });
});

export type WalletProvider = {
  request: (args: { method: string; params?: unknown[] | Record<string, unknown> }) => Promise<unknown>;
  on?: (event: string, listener: (...args: unknown[]) => void) => void;
  removeListener?: (event: string, listener: (...args: unknown[]) => void) => void;
};

declare global {
  interface Window { ethereum?: WalletProvider }
}

export function requireWallet(): WalletProvider {
  if (!window.ethereum) throw new Error("MetaMask was not found. Install or unlock MetaMask, then reload this page.");
  return window.ethereum;
}

export async function walletCall(to: string, data: string, from: string): Promise<bigint> {
  const raw = await requireWallet().request({ method: "eth_call", params: [{ to, data, from }, "latest"] });
  if (typeof raw !== "string" || !/^0x[0-9a-fA-F]+$/.test(raw)) throw new Error("Wallet returned an invalid token read.");
  return BigInt(raw);
}

export async function tokenBalance(token: string, owner: string): Promise<bigint> {
  return walletCall(token, `0x70a08231${owner.slice(2).toLowerCase().padStart(64, "0")}`, owner);
}

export async function tokenAllowance(token: string, owner: string, spender: string): Promise<bigint> {
  return walletCall(token, `0xdd62ed3e${owner.slice(2).toLowerCase().padStart(64, "0")}${spender.slice(2).toLowerCase().padStart(64, "0")}`, owner);
}

export async function approveExact(token: string, spender: string, owner: string, atoms: bigint): Promise<string> {
  const data = `0x095ea7b3${owner.slice(2).toLowerCase().padStart(64, "0")}${atoms.toString(16).padStart(64, "0")}`;
  const hash = await requireWallet().request({ method: "eth_sendTransaction", params: [{ from: owner, to: token, data, value: "0x0" }] });
  if (typeof hash !== "string") throw new Error("Wallet did not return an approval transaction hash.");
  return hash;
}

export async function waitReceipt(hash: string, timeoutMs = 180_000): Promise<{ status: bigint; blockNumber: bigint }> {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const raw = await requireWallet().request({ method: "eth_getTransactionReceipt", params: [hash] });
    if (raw && typeof raw === "object") {
      const receipt = raw as { status?: string; blockNumber?: string };
      return { status: BigInt(receipt.status || "0x0"), blockNumber: BigInt(receipt.blockNumber || "0x0") };
    }
    await new Promise((resolve) => window.setTimeout(resolve, 1200));
  }
  throw new Error("Transaction is still pending. Its hash is saved on screen; you can refresh status safely.");
}

import type { PrivateSettlementConfig } from "../api";
import { formatUnitsExact } from "../amounts";
import type { WalletAmounts } from "./types";
import { shortValue } from "./types";

function networkName(chainId: bigint | null): string {
  if (chainId === null) return "Unknown";
  if (chainId === 31337n) return "CipherMesh Local Test EVM";
  if (chainId === 11155111n) return "Sepolia";
  return `Chain ${chainId}`;
}

export function WalletAndNetwork({
  config, account, chainId, networkMatches, role, participantMatch, walletAmounts,
  onConnect, onSwitchNetwork,
}: {
  config: PrivateSettlementConfig | null;
  account: string;
  chainId: bigint | null;
  networkMatches: boolean;
  role: string;
  participantMatch: string;
  walletAmounts: WalletAmounts | null;
  onConnect: () => void;
  onSwitchNetwork: () => void;
}) {
  return <section className="private-settlement-panel private-settlement-wallet">
    <div><p className="eyebrow">STEP 1 · WALLET AND NETWORK</p><h2>{account ? "Wallet connected" : "Connect a MetaMask wallet"}</h2>
      <p className="private-settlement-subtle">Each participant connects their own wallet. Account changes clear the previous account's local signing prompt while server-verified signatures remain queryable.</p></div>
    <button type="button" onClick={onConnect}>{account ? "Reconnect wallet" : "Connect MetaMask"}</button>
    <div className="private-settlement-wallet-meta">
      <span>Account <b>{account || "Not connected"}</b></span>
      <span>Chain ID <b>{chainId === null ? "Unknown" : String(chainId)}</b></span>
      <span>Network <b>{networkName(chainId)}{networkMatches ? " · configured" : " · switch required"}</b></span>
      <span>Role <b>{role}</b></span>
      <span>Participant status <b>{participantMatch}</b></span>
      <span>Settlement contract <b>{config ? shortValue(config.settlementContract) : "Configuration unavailable"}</b></span>
    </div>
    {config && !networkMatches && <button className="private-settlement-secondary" type="button" onClick={onSwitchNetwork}>Switch to configured chain {config.chainId}</button>}
    {config && account && networkMatches && <div className="private-settlement-wallet-meta">
      <span>tBTC balance <b>{walletAmounts ? formatUnitsExact(walletAmounts.base, config.baseDecimals) : "Reading…"}</b></span>
      <span>tUSDC balance <b>{walletAmounts ? formatUnitsExact(walletAmounts.quote, config.quoteDecimals) : "Reading…"}</b></span>
      <span>tBTC allowance <b>{walletAmounts ? formatUnitsExact(walletAmounts.baseAllowance, config.baseDecimals) : "Reading…"}</b></span>
      <span>tUSDC allowance <b>{walletAmounts ? formatUnitsExact(walletAmounts.quoteAllowance, config.quoteDecimals) : "Reading…"}</b></span>
    </div>}
  </section>;
}

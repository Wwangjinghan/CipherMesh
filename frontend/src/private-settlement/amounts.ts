export function parseUnitsExact(input: string, decimals: number): bigint {
  const value = input.trim();
  if (!/^\d+(?:\.\d*)?$/.test(value)) throw new Error("Enter a non-negative decimal amount.");
  const [whole, fraction = ""] = value.split(".");
  if (fraction.length > decimals) throw new Error(`This token supports at most ${decimals} decimal places.`);
  return BigInt(whole) * 10n ** BigInt(decimals) + BigInt((fraction + "0".repeat(decimals)).slice(0, decimals) || "0");
}

export function parsePriceAtoms(input: string, quoteDecimals: number, baseDecimals: number): bigint {
  const value = input.trim();
  if (!/^\d+(?:\.\d*)?$/.test(value)) throw new Error("Enter a positive price in USDC per BTC.");
  const [whole, fraction = ""] = value.split(".");
  if (fraction.length > 8) throw new Error("Price supports at most eight decimal places.");
  const scale = 10n ** BigInt(fraction.length);
  const numerator = (BigInt(whole) * scale + BigInt(fraction || "0")) * 10n ** BigInt(quoteDecimals);
  const denominator = scale * 10n ** BigInt(baseDecimals);
  if (numerator % denominator !== 0n) throw new Error("This price cannot be represented as an integer token-atom ratio.");
  const atoms = numerator / denominator;
  if (atoms === 0n) throw new Error("Price rounds below one quote atom per base atom.");
  return atoms;
}

export function formatUnitsExact(atomsInput: bigint | string | number, decimals: number, maxFraction = decimals): string {
  const atoms = BigInt(atomsInput);
  const scale = 10n ** BigInt(decimals);
  const whole = atoms / scale;
  const remainder = atoms % scale;
  if (remainder === 0n || maxFraction === 0) return whole.toString();
  const fraction = remainder.toString().padStart(decimals, "0").slice(0, maxFraction).replace(/0+$/, "");
  return fraction ? `${whole}.${fraction}` : whole.toString();
}

export function formatPrice(atomsPerBase: bigint | string | number, quoteDecimals: number, baseDecimals: number): string {
  const numerator = BigInt(atomsPerBase) * 10n ** BigInt(baseDecimals);
  const denominator = 10n ** BigInt(quoteDecimals);
  const whole = numerator / denominator;
  const rem = numerator % denominator;
  if (rem === 0n) return whole.toString();
  const fraction = (rem * 100_000_000n / denominator).toString().padStart(8, "0").replace(/0+$/, "");
  return `${whole}.${fraction}`;
}

export function uintWord(value: bigint | string): string {
  const raw = BigInt(value);
  if (raw < 0n || raw >= 1n << 256n) throw new Error("Value is outside uint256 range.");
  return raw.toString(16).padStart(64, "0");
}

export function addressWord(address: string): string {
  if (!/^0x[0-9a-fA-F]{40}$/.test(address)) throw new Error("Invalid EVM address.");
  return address.slice(2).toLowerCase().padStart(64, "0");
}

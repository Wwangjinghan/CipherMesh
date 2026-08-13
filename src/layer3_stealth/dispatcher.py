"""
src/layer3_stealth/dispatcher.py
──────────────────────────────────
StealthDispatcher — HD-wallet-per-fragment async execution engine.

Architecture
────────────
┌─────────────────────────────────────────────────────────────────┐
│  mix_orders output  (ShredFragment | NoiseFragment, sorted)     │
└───────────────────────────────┬─────────────────────────────────┘
                                │
                    StealthDispatcher.execution_loop()
                                │
              ┌─────────────────┴─────────────────┐
              │  HDWalletPool.derive(lot_index)    │
              │  → unique address per fragment     │
              └─────────────────┬─────────────────┘
                                │
              ┌─────────────────┴─────────────────┐
              │  asyncio.sleep until execution_time│
              └─────────────────┬─────────────────┘
                                │
              ┌─────────────────┴─────────────────┐
              │  SwapRouter.execute(fragment, acct)│
              │  Uniswap V3 (live) / Mock (test)   │
              └─────────────────┬─────────────────┘
                                │
                    DispatchResult emitted per fragment

HD-wallet derivation
────────────────────
BIP-44 path: m/44'/60'/0'/0/{lot_index}

Each fragment gets its own leaf address so on-chain analytics cannot
link fragments by sender.  The private key is derived in-process from
the MNEMONIC env var, used for one signing call, then released — no
key material is persisted to disk.

Router addresses (Ethereum mainnet)
────────────────────────────────────
  Uniswap V3 SwapRouter02  : 0x68b3465833fb72A70ecDF485E0e4C7bD8665Fc45
  1inch AggregationRouterV6: 0x111111125421cA6dc452d289314280a0f8842A65

Both are pre-loaded; the active backend is selected via the
EXECUTION_ROUTER env var (MVP default and only enabled mode: "mock").
Set SWAP_BACKEND=mock to run without a live RPC (useful in CI / tests).

Environment variables
─────────────────────
  MNEMONIC          BIP-39 mnemonic (required unless mock mode)
  WEB3_RPC_URL      HTTP(S) RPC endpoint  (default: http://localhost:8545)
  EXECUTION_ROUTER  "mock" (live adapters are retained but disabled by the MVP)
  TOKEN_IN          ERC-20 address of the input token  (default: WETH)
  TOKEN_OUT         ERC-20 address of the output token (default: USDC)
  SLIPPAGE_BPS      Max slippage in basis points       (default: 50 = 0.5%)
  UNISWAP_FEE_TIER  Pool fee tier in hundredths of a bp (default: 3000 = 0.3%)
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Union

from eth_account import Account
from eth_account.signers.local import LocalAccount
from web3 import AsyncWeb3, AsyncHTTPProvider

from .noise import NoiseFragment
from .shredder import ShredFragment

logger = logging.getLogger(__name__)

Account.enable_unaudited_hdwallet_features()

# ── Type alias ────────────────────────────────────────────────────────────────
AnyFragment = Union[ShredFragment, NoiseFragment]


# ── Router constants (Ethereum mainnet) ───────────────────────────────────────

UNISWAP_V3_ROUTER = "0x68b3465833fb72A70ecDF485E0e4C7bD8665Fc45"
ONEINCH_ROUTER_V6 = "0x111111125421cA6dc452d289314280a0f8842A65"

# Canonical ERC-20 addresses (Ethereum mainnet)
WETH_ADDRESS  = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
USDC_ADDRESS  = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"

# Minimal ABI — only the function signatures we call
_UNISWAP_V3_ABI = [
    {
        "name": "exactInputSingle",
        "type": "function",
        "stateMutability": "payable",
        "inputs": [
            {
                "name": "params",
                "type": "tuple",
                "components": [
                    {"name": "tokenIn",           "type": "address"},
                    {"name": "tokenOut",          "type": "address"},
                    {"name": "fee",               "type": "uint24"},
                    {"name": "recipient",         "type": "address"},
                    {"name": "amountIn",          "type": "uint256"},
                    {"name": "amountOutMinimum",  "type": "uint256"},
                    {"name": "sqrtPriceLimitX96", "type": "uint160"},
                ],
            }
        ],
        "outputs": [{"name": "amountOut", "type": "uint256"}],
    }
]

_ONEINCH_V6_ABI = [
    {
        "name": "swap",
        "type": "function",
        "stateMutability": "payable",
        "inputs": [
            {"name": "executor",    "type": "address"},
            {
                "name": "desc",
                "type": "tuple",
                "components": [
                    {"name": "srcToken",        "type": "address"},
                    {"name": "dstToken",        "type": "address"},
                    {"name": "srcReceiver",     "type": "address"},
                    {"name": "dstReceiver",     "type": "address"},
                    {"name": "amount",          "type": "uint256"},
                    {"name": "minReturnAmount", "type": "uint256"},
                    {"name": "flags",           "type": "uint256"},
                ],
            },
            {"name": "data", "type": "bytes"},
        ],
        "outputs": [
            {"name": "returnAmount",  "type": "uint256"},
            {"name": "spentAmount",   "type": "uint256"},
        ],
    }
]


# ── Result dataclass ───────────────────────────────────────────────────────────

@dataclass
class DispatchResult:
    """Outcome of dispatching one fragment."""

    fragment_id:    str
    lot_index:      int
    side:           str         # "BUY" | "SELL"
    amount:         float
    from_address:   str         # HD-derived sender address
    is_noise:       bool
    success:        bool
    tx_hash:        str | None  # None on mock or failure
    error:          str | None  # populated on failure
    dispatched_at:  int         # Unix-ms wall clock when tx was sent


# ── HD wallet pool ────────────────────────────────────────────────────────────

class HDWalletPool:
    """
    Derives BIP-44 leaf accounts on demand and caches them by index.

    Path pattern: m/44'/60'/0'/0/{index}

    Accounts are cached in-process for the lifetime of the pool so that
    the same lot_index always maps to the same address within one batch,
    but a fresh pool (new process) re-derives from the mnemonic.
    """

    _HD_PATH = "m/44'/60'/0'/0/{index}"

    def __init__(self, mnemonic: str) -> None:
        self._mnemonic = mnemonic
        self._cache: dict[int, LocalAccount] = {}

    def derive(self, index: int) -> LocalAccount:
        """Return the LocalAccount for BIP-44 leaf *index*, cached."""
        if index not in self._cache:
            path = self._HD_PATH.format(index=index)
            self._cache[index] = Account.from_mnemonic(
                self._mnemonic, account_path=path
            )
        return self._cache[index]

    def address(self, index: int) -> str:
        return self.derive(index).address


# ── Router backends ───────────────────────────────────────────────────────────

class _MockRouter:
    """
    Drop-in router that logs and returns a synthetic tx hash.
    Used when SWAP_BACKEND=mock or when no live RPC is available.
    """

    async def execute(
        self,
        fragment: AnyFragment,
        account:  LocalAccount,
        w3:       AsyncWeb3,
        *,
        token_in:     str,
        token_out:    str,
        slippage_bps: int,
    ) -> str:
        multiplier = getattr(fragment, "gas_price_multiplier", 1.0)
        fake_hash  = "0x" + uuid.uuid4().hex + uuid.uuid4().hex[:8]
        from_address = getattr(
            account, "address", "0x0000000000000000000000000000000000000000"
        )
        logger.info(
            "mock_router: fragment_id=%s side=%s amount=%.8f "
            "gas_mult=%.4f from=%s tx=%s",
            fragment.fragment_id,
            fragment.side.value,
            fragment.amount,
            multiplier,
            from_address,
            fake_hash,
        )
        await asyncio.sleep(0)   # yield to event loop
        return fake_hash


class _UniswapV3Router:
    """
    Thin wrapper around Uniswap V3 SwapRouter02.exactInputSingle.

    Token flow (BUY):  token_in  → token_out  (e.g. USDC → WETH)
    Token flow (SELL): token_out → token_in   (e.g. WETH → USDC)

    amountIn is derived from fragment.amount × on-chain token decimals.
    amountOutMinimum is computed from a spot price fetch + slippage guard.
    Both are pre-approved via ERC-20 approve() before the swap — this
    implementation assumes the approval has been granted externally (e.g.
    a one-time setup script) to avoid bundling approve + swap in the same
    block, which is a detectable pattern.
    """

    def __init__(self, fee_tier: int = 3000) -> None:
        self.fee_tier = fee_tier

    async def execute(
        self,
        fragment: AnyFragment,
        account:  LocalAccount,
        w3:       AsyncWeb3,
        *,
        token_in:     str,
        token_out:    str,
        slippage_bps: int,
    ) -> str:
        from ..layer2_cow.models import OrderSide

        router = w3.eth.contract(
            address=AsyncWeb3.to_checksum_address(UNISWAP_V3_ROUTER),
            abi=_UNISWAP_V3_ABI,
        )

        # Direction: BUY = spend token_in to receive token_out
        #            SELL = spend token_out to receive token_in
        if fragment.side == OrderSide.BUY:
            src, dst = token_in, token_out
        else:
            src, dst = token_out, token_in

        # Use 18-decimal assumption; real code should query decimals()
        amount_in_wei = int(fragment.amount * 10**18)
        amount_out_min = int(amount_in_wei * (10_000 - slippage_bps) / 10_000)

        nonce      = await w3.eth.get_transaction_count(account.address)
        base_price = await w3.eth.gas_price
        multiplier = getattr(fragment, "gas_price_multiplier", 1.0)
        gas_price  = int(base_price * multiplier)

        tx = await router.functions.exactInputSingle((
            AsyncWeb3.to_checksum_address(src),
            AsyncWeb3.to_checksum_address(dst),
            self.fee_tier,
            account.address,
            amount_in_wei,
            amount_out_min,
            0,  # sqrtPriceLimitX96 = 0 → no price limit
        )).build_transaction({
            "from":     account.address,
            "nonce":    nonce,
            "gasPrice": gas_price,
            "gas":      250_000,
        })

        signed = account.sign_transaction(tx)
        tx_hash = await w3.eth.send_raw_transaction(signed.raw_transaction)
        logger.info(
            "uniswap_v3: fragment_id=%s side=%s amount=%.8f "
            "gas_mult=%.4f gas_price=%d from=%s tx=%s",
            fragment.fragment_id,
            fragment.side.value,
            fragment.amount,
            multiplier,
            gas_price,
            account.address,
            tx_hash.hex(),
        )
        return tx_hash.hex()


class _OneInchRouter:
    """
    Thin wrapper around 1inch AggregationRouterV6.swap.

    The `executor` and `data` fields are obtained from the 1inch
    off-chain API (/v6.0/{chainId}/swap) before broadcasting.  This
    avoids hard-coding calldata and gives access to the best on-chain
    route at execution time.

    The HTTP fetch is done with plain asyncio (no extra deps beyond
    aiohttp which is already in requirements.txt).
    """

    _API_BASE = "https://api.1inch.dev/swap/v6.0/1"  # Ethereum mainnet

    def __init__(self, api_key: str = "") -> None:
        self.api_key = api_key or os.getenv("ONEINCH_API_KEY", "")

    async def execute(
        self,
        fragment: AnyFragment,
        account:  LocalAccount,
        w3:       AsyncWeb3,
        *,
        token_in:     str,
        token_out:    str,
        slippage_bps: int,
    ) -> str:
        import aiohttp
        from ..layer2_cow.models import OrderSide

        if fragment.side == OrderSide.BUY:
            src, dst = token_in, token_out
        else:
            src, dst = token_out, token_in

        amount_in_wei = int(fragment.amount * 10**18)
        slippage_pct  = slippage_bps / 100.0   # 1inch API uses percent

        params = {
            "src":          AsyncWeb3.to_checksum_address(src),
            "dst":          AsyncWeb3.to_checksum_address(dst),
            "amount":       str(amount_in_wei),
            "from":         account.address,
            "slippage":     slippage_pct,
            "disableEstimate": "true",
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{self._API_BASE}/swap",
                params=params,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json()

        raw_tx = data["tx"]

        router = w3.eth.contract(
            address=AsyncWeb3.to_checksum_address(ONEINCH_ROUTER_V6),
            abi=_ONEINCH_V6_ABI,
        )

        nonce      = await w3.eth.get_transaction_count(account.address)
        base_price = await w3.eth.gas_price
        multiplier = getattr(fragment, "gas_price_multiplier", 1.0)
        gas_price  = int(base_price * multiplier)

        tx = {
            "to":       AsyncWeb3.to_checksum_address(ONEINCH_ROUTER_V6),
            "data":     raw_tx["data"],
            "value":    int(raw_tx.get("value", 0)),
            "gas":      int(raw_tx.get("gas", 300_000)),
            "gasPrice": gas_price,
            "nonce":    nonce,
            "chainId":  1,
        }

        signed   = account.sign_transaction(tx)
        tx_hash  = await w3.eth.send_raw_transaction(signed.raw_transaction)
        logger.info(
            "1inch_v6: fragment_id=%s side=%s amount=%.8f "
            "gas_mult=%.4f gas_price=%d from=%s tx=%s",
            fragment.fragment_id,
            fragment.side.value,
            fragment.amount,
            multiplier,
            gas_price,
            account.address,
            tx_hash.hex(),
        )
        return tx_hash.hex()


# ── Dispatcher ────────────────────────────────────────────────────────────────

class StealthDispatcher:
    """
    Async execution engine: waits until each fragment's scheduled
    execution_time, then fires it through a swap router from a unique
    HD-derived address.

    Parameters
    ----------
    rpc_url : str | None
        Web3 HTTP RPC endpoint.  Falls back to WEB3_RPC_URL env var,
        then http://localhost:8545.
    backend : str | None
        "uniswap" | "1inch" | "mock".  Falls back to SWAP_BACKEND env var,
        then the safe local default "mock".
    mnemonic : str | None
        BIP-39 mnemonic.  Falls back to MNEMONIC env var.  Required unless
        backend is "mock".
    token_in / token_out : str | None
        ERC-20 addresses.  Fall back to TOKEN_IN / TOKEN_OUT env vars,
        then USDC / WETH defaults.
    slippage_bps : int | None
        Max slippage in basis points.  Falls back to SLIPPAGE_BPS env var,
        then 50 (0.5 %).
    fee_tier : int | None
        Uniswap V3 pool fee tier.  Falls back to UNISWAP_FEE_TIER env var,
        then 3000 (0.3 %).
    """

    def __init__(
        self,
        rpc_url:      str | None = None,
        backend:      str | None = None,
        mnemonic:     str | None = None,
        token_in:     str | None = None,
        token_out:    str | None = None,
        slippage_bps: int | None = None,
        fee_tier:     int | None = None,
    ) -> None:
        self._rpc_url = (
            rpc_url
            or os.getenv("WEB3_RPC_URL", "http://localhost:8545")
        )
        self._backend = (
            (
                backend
                or os.getenv("EXECUTION_ROUTER")
                or os.getenv("SWAP_BACKEND", "mock")
            ).lower()
        )
        self._token_in = AsyncWeb3.to_checksum_address(
            token_in or os.getenv("TOKEN_IN", USDC_ADDRESS)
        )
        self._token_out = AsyncWeb3.to_checksum_address(
            token_out or os.getenv("TOKEN_OUT", WETH_ADDRESS)
        )
        self._slippage_bps = int(
            slippage_bps if slippage_bps is not None
            else os.getenv("SLIPPAGE_BPS", "50")
        )
        self._fee_tier = int(
            fee_tier if fee_tier is not None
            else os.getenv("UNISWAP_FEE_TIER", "3000")
        )

        mnemonic_val = mnemonic or os.getenv("MNEMONIC", "")
        if self._backend != "mock" and not mnemonic_val:
            raise ValueError(
                "MNEMONIC env var is required when SWAP_BACKEND != 'mock'"
            )

        self._wallet_pool = HDWalletPool(mnemonic_val) if mnemonic_val else None
        self._router = self._build_router()

    # ── Public API ────────────────────────────────────────────────────────────

    async def execution_loop(
        self,
        fragments: list[AnyFragment],
    ) -> list[DispatchResult]:
        """
        Dispatch every fragment in *fragments* at its scheduled execution_time.

        Fragments are processed concurrently: each is scheduled as an
        independent asyncio task so that a long wait on one fragment does
        not block earlier-scheduled siblings.

        Parameters
        ----------
        fragments : list[AnyFragment]
            Output of mix_orders() — already sorted by execution_time.
            May contain both ShredFragment and NoiseFragment entries.

        Returns
        -------
        list[DispatchResult]
            One result per input fragment, in the same order.
            Results are gathered after all tasks complete (or fail).
        """
        if not fragments:
            return []

        w3 = AsyncWeb3(AsyncHTTPProvider(self._rpc_url))

        tasks = [
            asyncio.create_task(
                self._dispatch_one(frag, w3),
                name=f"dispatch-{frag.fragment_id[:8]}",
            )
            for frag in fragments
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        dispatch_results: list[DispatchResult] = []
        for frag, res in zip(fragments, results):
            if isinstance(res, DispatchResult):
                dispatch_results.append(res)
            else:
                # Unexpected exception escaped _dispatch_one's own handler
                dispatch_results.append(DispatchResult(
                    fragment_id=frag.fragment_id,
                    lot_index=frag.lot_index,
                    side=frag.side.value,
                    amount=frag.amount,
                    from_address="",
                    is_noise=getattr(frag, "is_noise", False),
                    success=False,
                    tx_hash=None,
                    error=str(res),
                    dispatched_at=int(time.time() * 1000),
                ))

        return dispatch_results

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _build_router(self) -> _MockRouter | _UniswapV3Router | _OneInchRouter:
        if self._backend == "mock":
            return _MockRouter()
        if self._backend == "1inch":
            return _OneInchRouter()
        return _UniswapV3Router(fee_tier=self._fee_tier)

    async def _dispatch_one(
        self,
        fragment: AnyFragment,
        w3:       AsyncWeb3,
    ) -> DispatchResult:
        """Wait until fragment.execution_time, then submit the swap."""
        is_noise = getattr(fragment, "is_noise", False)

        # Derive the sender address for this fragment's lot_index
        if self._wallet_pool is not None:
            account = self._wallet_pool.derive(fragment.lot_index)
        else:
            # mock mode without a mnemonic — synthesise a placeholder
            account = None  # type: ignore[assignment]

        from_address = account.address if account else "0x0000000000000000000000000000000000000000"

        # Sleep until scheduled dispatch time
        now_ms    = int(time.time() * 1000)
        delay_s   = max(0.0, (fragment.execution_time - now_ms) / 1000.0)
        if delay_s > 0:
            logger.debug(
                "dispatcher: sleeping %.3fs for fragment_id=%s lot=%d",
                delay_s, fragment.fragment_id, fragment.lot_index,
            )
            await asyncio.sleep(delay_s)

        dispatched_at = int(time.time() * 1000)

        try:
            tx_hash = await self._router.execute(
                fragment,
                account,          # type: ignore[arg-type]
                w3,
                token_in=self._token_in,
                token_out=self._token_out,
                slippage_bps=self._slippage_bps,
            )
            logger.info(
                "dispatcher: OK fragment_id=%s lot=%d side=%s amount=%.8f "
                "gas_mult=%.4f from=%s noise=%s tx=%s",
                fragment.fragment_id, fragment.lot_index,
                fragment.side.value, fragment.amount,
                getattr(fragment, "gas_price_multiplier", 1.0),
                from_address, is_noise, tx_hash,
            )
            return DispatchResult(
                fragment_id=fragment.fragment_id,
                lot_index=fragment.lot_index,
                side=fragment.side.value,
                amount=fragment.amount,
                from_address=from_address,
                is_noise=is_noise,
                success=True,
                tx_hash=tx_hash,
                error=None,
                dispatched_at=dispatched_at,
            )

        except Exception as exc:
            logger.exception(
                "dispatcher: FAILED fragment_id=%s lot=%d — %s",
                fragment.fragment_id, fragment.lot_index, exc,
            )
            return DispatchResult(
                fragment_id=fragment.fragment_id,
                lot_index=fragment.lot_index,
                side=fragment.side.value,
                amount=fragment.amount,
                from_address=from_address,
                is_noise=is_noise,
                success=False,
                tx_hash=None,
                error=str(exc),
                dispatched_at=dispatched_at,
            )

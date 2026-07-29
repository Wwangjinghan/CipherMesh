"""
CipherMesh — ezkl ZK Pipeline Manager
======================================
Wraps the four-stage ezkl workflow for the BollingerBandModel:

  Stage 1  export_onnx()            — trace model → model.onnx
  Stage 2  generate_ezkl_settings() — gen_settings + calibrate (vis_scale=25)
  Stage 3  perform_setup()          — KZG SRS → proving key (PK) + verifying key (VK)
  Stage 4  gen_zk_proof()           — live prices → witness.json → proof.json

All file paths are relative to a configurable ``work_dir`` (default "zk_artifacts/").
Each stage is idempotent: re-running skips work that is already done unless
``force=True`` is passed.

Usage
-----
    from src.privacy.ezkl_manager import EzklManager

    mgr = EzklManager()
    mgr.export_onnx()
    mgr.generate_ezkl_settings(calibration_prices=prices)
    mgr.perform_setup()
    proof_path = mgr.gen_zk_proof(live_prices=prices)
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Sequence

import torch

import ezkl

from .zk_model import BollingerBandModel

logger = logging.getLogger(__name__)

# ── defaults ──────────────────────────────────────────────────────────────────
_DEFAULT_WORK_DIR  = Path("zk_artifacts")
_DEFAULT_WINDOW    = 20
_DEFAULT_STD_MULT  = 2.0

# _VIS_SCALE=25 is the design-target quantization precision:
#   quantized_value = normalised_price × 2^25 ≈ 10^8  (for price ≈ 3.0)
#
# However, BB std computation squares intermediate values (scale doubles).
# The Halo2 decomposition limit (base=2^14, n=2 → max 2^28) means that for
# normalised prices ≈ 3.0:
#   deviation ≈ 0.1 → at scale s, (0.1 × 2^s)² × 20 < 2^28
#   → s < 14
# Therefore calibrate_settings auto-selects the optimal scale (typically 7–13)
# rather than being pinned to 25.  _VIS_SCALE=25 is kept as a documented
# intent and used as the upper bound for the calibration search.
_VIS_SCALE          = 25
_PRICE_NORMALIZER   = 1_000.0   # ETH 3 000 → 3.0,  BTC 60 000 → 60.0


class EzklManager:
    """
    Manages the full ezkl ZK pipeline for BollingerBandModel.

    Parameters
    ----------
    window_size : int
        Must match the window used in the live alpha pipeline (default 20).
    std_mult : float
        Bollinger Band multiplier (default 2.0).
    work_dir : str | Path
        Directory where all artifacts are written (created if absent).
    """

    def __init__(
        self,
        window_size: int = _DEFAULT_WINDOW,
        std_mult: float  = _DEFAULT_STD_MULT,
        work_dir: str | Path = _DEFAULT_WORK_DIR,
    ) -> None:
        self.window_size = window_size
        self.std_mult    = std_mult
        self.work_dir    = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)

        self._model = BollingerBandModel(window_size=window_size, std_mult=std_mult)
        self._model.eval()

    # ── artifact paths ────────────────────────────────────────────────────────

    @property
    def onnx_path(self) -> Path:
        return self.work_dir / "model.onnx"

    @property
    def compiled_path(self) -> Path:
        return self.work_dir / "model.compiled"

    @property
    def settings_path(self) -> Path:
        return self.work_dir / "settings.json"

    @property
    def calibration_path(self) -> Path:
        return self.work_dir / "calibration.json"

    @property
    def srs_path(self) -> Path:
        return self.work_dir / "kzg.srs"

    @property
    def pk_path(self) -> Path:
        return self.work_dir / "pk.key"

    @property
    def vk_path(self) -> Path:
        return self.work_dir / "vk.key"

    @property
    def witness_path(self) -> Path:
        return self.work_dir / "witness.json"

    @property
    def proof_path(self) -> Path:
        return self.work_dir / "proof.json"

    # ── Stage 1: Export ───────────────────────────────────────────────────────

    def export_onnx(self, force: bool = False) -> Path:
        """
        Trace BollingerBandModel and export to ONNX.

        The dummy input shape is (1, window_size); torch.jit.trace freezes
        the computation graph — no Python control flow survives into the ONNX,
        which is the contract ezkl requires.

        Parameters
        ----------
        force : bool
            Re-export even if model.onnx already exists.

        Returns
        -------
        Path to the exported model.onnx.
        """
        if self.onnx_path.exists() and not force:
            logger.info("export_onnx: %s already exists, skipping.", self.onnx_path)
            return self.onnx_path

        dummy = torch.linspace(90.0, 110.0, self.window_size).unsqueeze(0)

        # Freeze computation graph via TorchScript trace first so the legacy
        # ONNX exporter receives a fully static graph — required by ezkl.
        # dynamo=False selects the TorchScript-based exporter (torch 2.x+).
        traced = torch.jit.trace(self._model, dummy)
        torch.onnx.export(
            traced,
            (dummy,),
            str(self.onnx_path),
            input_names=["prices"],
            output_names=["signal", "upper", "middle", "lower", "bandwidth"],
            opset_version=18,
            dynamo=False,
            do_constant_folding=True,
        )
        logger.info("export_onnx: wrote %s", self.onnx_path)
        return self.onnx_path

    # ── Stage 2: Settings ─────────────────────────────────────────────────────

    def generate_ezkl_settings(
        self,
        calibration_prices: Sequence[float] | None = None,
        force: bool = False,
        calibrate: bool = True,
    ) -> Path:
        """
        Generate and calibrate ezkl circuit settings.

        Steps
        -----
        1. ``ezkl.gen_settings`` — infer base settings from the ONNX graph.
        2. Write a calibration data file (JSON) from ``calibration_prices``.
        3. ``ezkl.calibrate_settings`` — tune lookup tables for the data range,
           using ``vis_scale=25`` (≈ 10^8 fixed-point precision for price data).

        Parameters
        ----------
        calibration_prices : sequence of float, optional
            Representative price window for calibration.  If omitted a synthetic
            BTC-range window (30 000 – 35 000) is used so that the circuit scales
            are tuned for realistic magnitudes without requiring live data.
        force : bool
            Regenerate even if settings.json already exists.

        Returns
        -------
        Path to the calibrated settings.json.
        """
        if self.settings_path.exists() and not force:
            logger.info("generate_ezkl_settings: %s exists, skipping.", self.settings_path)
            return self.settings_path

        if not self.onnx_path.exists():
            raise FileNotFoundError(
                f"ONNX model not found at {self.onnx_path}. "
                "Run export_onnx() first."
            )

        # ── run args: visibility config ────────────────────────────────────────
        # input_scale is NOT set here — calibrate_settings will search over
        # scales=[_VIS_SCALE] below.  Forcing it in gen_settings can conflict
        # with the calibration search and cause overflow for some price ranges.
        run_args = ezkl.PyRunArgs()
        run_args.input_visibility  = "public"
        run_args.output_visibility = "public"
        run_args.param_visibility  = "fixed"

        # ── gen_settings ───────────────────────────────────────────────────────
        res = ezkl.gen_settings(
            model=str(self.onnx_path),
            output=str(self.settings_path),
            py_run_args=run_args,
        )
        if not res:
            raise RuntimeError("ezkl.gen_settings returned False")
        logger.info("generate_ezkl_settings: gen_settings wrote %s", self.settings_path)

        # ── calibration data (normalised) ──────────────────────────────────────
        # Prices are divided by _PRICE_NORMALIZER (1 000) before the circuit so
        # that quantized = normalised_price × 2^25 ≈ 3 × 3.3e7 ≈ 10^8, which
        # fits inside the Halo2 decomposition limit.
        if calibration_prices is None:
            import math
            calibration_prices = [
                3_000.0 + 200.0 * math.sin(i / self.window_size * math.pi)
                for i in range(self.window_size)
            ]

        prices_list = [p / _PRICE_NORMALIZER
                       for p in list(calibration_prices)[-self.window_size:]]
        cal_data = {"input_data": [prices_list]}
        self.calibration_path.write_text(json.dumps(cal_data), encoding="utf-8")
        logger.info(
            "generate_ezkl_settings: calibration data written to %s "
            "(%d normalised prices, range [%.3f, %.3f])",
            self.calibration_path, len(prices_list),
            min(prices_list), max(prices_list),
        )

        # ── calibrate_settings ─────────────────────────────────────────────────
        # scales=None → ezkl auto-selects the best scale for the normalised
        # input range.  _VIS_SCALE=25 is the precision target but std squaring
        # means the practical usable scale is ≤14 for prices ≈ 3.0; ezkl
        # discovers this automatically and records the chosen scale in the
        # output settings.json.
        if calibrate:
            self.calibrate_ezkl_settings(calibration_prices=calibration_prices)
        return self.settings_path

    def calibrate_ezkl_settings(
        self,
        calibration_prices: Sequence[float] | None = None,
        *,
        scales: list[int] | None = None,
        max_logrows: int | None = None,
    ) -> Path:
        if calibration_prices is not None:
            prices_list = [
                p / _PRICE_NORMALIZER
                for p in list(calibration_prices)[-self.window_size:]
            ]
            self.calibration_path.write_text(
                json.dumps({"input_data": [prices_list]}), encoding="utf-8"
            )
        res = ezkl.calibrate_settings(
            data=str(self.calibration_path),
            model=str(self.onnx_path),
            settings=str(self.settings_path),
            target="resources",
            scales=scales,
            max_logrows=max_logrows,
        )
        if not res:
            raise RuntimeError("ezkl.calibrate_settings returned False")
        logger.info("generate_ezkl_settings: calibrated settings at %s", self.settings_path)

        return self.settings_path

    # ── Stage 3: Setup ────────────────────────────────────────────────────────

    def perform_setup(self, force: bool = False) -> tuple[Path, Path]:
        """
        Generate the KZG structured reference string (SRS) and derive
        the proving key (PK) and verifying key (VK).

        The SRS size is read from the calibrated settings.json so that the
        correct power-of-two logrows is used automatically.

        Parameters
        ----------
        force : bool
            Redo setup even if pk.key / vk.key already exist.

        Returns
        -------
        (pk_path, vk_path)
        """
        if self.pk_path.exists() and self.vk_path.exists() and not force:
            logger.info("perform_setup: keys already exist, skipping.")
            return self.pk_path, self.vk_path

        for required, name in [
            (self.onnx_path,     "model.onnx"),
            (self.settings_path, "settings.json"),
        ]:
            if not required.exists():
                raise FileNotFoundError(
                    f"{name} not found at {required}. "
                    "Run export_onnx() and generate_ezkl_settings() first."
                )

        self.compile_circuit()
        self.generate_srs()
        return self.setup_keys()

    def compile_circuit(self) -> Path:
        res = ezkl.compile_circuit(
            model=str(self.onnx_path),
            compiled_circuit=str(self.compiled_path),
            settings_path=str(self.settings_path),
        )
        if not res:
            raise RuntimeError("ezkl.compile_circuit returned False")
        return self.compiled_path

    def generate_srs(self) -> Path:
        # ── generate SRS locally ───────────────────────────────────────────────
        # gen_srs performs a local KZG trusted-setup simulation — no network
        # access or event loop needed (unlike get_srs which requires Tokio).
        # logrows is read from the calibrated settings.json so the SRS size
        # exactly matches the circuit.
        with open(self.settings_path, encoding="utf-8") as f:
            settings = json.load(f)
        logrows: int = (
            settings.get("run_args", {}).get("logrows")
            or settings.get("logrows")
            or 17
        )

        ezkl.gen_srs(srs_path=str(self.srs_path), logrows=logrows)
        logger.info("perform_setup: SRS ready at %s (logrows=%d)", self.srs_path, logrows)
        return self.srs_path

    def setup_keys(self) -> tuple[Path, Path]:
        # ── setup: derive PK + VK ──────────────────────────────────────────────
        res = ezkl.setup(
            model=str(self.compiled_path),
            vk_path=str(self.vk_path),
            pk_path=str(self.pk_path),
            srs_path=str(self.srs_path),
        )
        if not res:
            raise RuntimeError("ezkl.setup returned False")

        logger.info("perform_setup: PK → %s", self.pk_path)
        logger.info("perform_setup: VK → %s", self.vk_path)
        return self.pk_path, self.vk_path

    # ── Stage 4: Prove ────────────────────────────────────────────────────────

    def gen_zk_proof(
        self,
        live_prices: Sequence[float],
        force: bool = True,
    ) -> Path:
        """
        Generate a ZK proof for a live price window.

        Steps
        -----
        1. Validate and trim ``live_prices`` to exactly ``window_size`` entries.
        2. Write ``input.json`` (ezkl witness input format).
        3. ``ezkl.gen_witness`` — evaluate the circuit, write witness.json.
        4. ``ezkl.prove``       — generate the Groth16/KZG proof, write proof.json.

        Parameters
        ----------
        live_prices : sequence of float
            At least ``window_size`` recent prices (most recent last).
            Extra leading prices are trimmed; the last ``window_size`` are used.
        force : bool
            Overwrite existing witness.json / proof.json (default True since
            live data changes every call).

        Returns
        -------
        Path to proof.json.
        """
        for required, name in [
            (self.compiled_path, "model.compiled"),
            (self.settings_path, "settings.json"),
            (self.pk_path,       "pk.key"),
            (self.vk_path,       "vk.key"),
            (self.srs_path,      "kzg.srs"),
        ]:
            if not required.exists():
                raise FileNotFoundError(
                    f"{name} not found at {required}. "
                    "Run all prior stages first."
                )

        prices = list(live_prices)
        if len(prices) < self.window_size:
            raise ValueError(
                f"gen_zk_proof requires ≥{self.window_size} prices, "
                f"got {len(prices)}."
            )
        raw_window = prices[-self.window_size:]

        # ── normalise: divide by _PRICE_NORMALIZER before the circuit ─────────
        # Must match the normalisation applied during calibrate_settings so that
        # the circuit's fixed-point quantization (scale=25) covers the range.
        window = [p / _PRICE_NORMALIZER for p in raw_window]

        # ── write ezkl input JSON ──────────────────────────────────────────────
        input_path = self.work_dir / "input.json"
        input_data = {"input_data": [window]}
        input_path.write_text(json.dumps(input_data), encoding="utf-8")
        logger.info(
            "gen_zk_proof: input written to %s  "
            "(raw window[0]=%.2f…[−1]=%.2f  normalised ÷%.0f)",
            input_path, raw_window[0], raw_window[-1], _PRICE_NORMALIZER,
        )

        # ── generate witness ───────────────────────────────────────────────────
        self.generate_witness(live_prices)
        return self.prove_witness()

    def generate_witness(self, live_prices: Sequence[float]) -> Path:
        prices = list(live_prices)
        if len(prices) < self.window_size:
            raise ValueError(
                f"generate_witness requires ≥{self.window_size} prices, got {len(prices)}."
            )
        window = [p / _PRICE_NORMALIZER for p in prices[-self.window_size:]]
        input_path = self.work_dir / "input.json"
        input_path.write_text(
            json.dumps({"input_data": [window]}), encoding="utf-8"
        )
        res = ezkl.gen_witness(
            data=str(input_path),
            model=str(self.compiled_path),
            output=str(self.witness_path),
            vk_path=str(self.vk_path),
            srs_path=str(self.srs_path),
        )
        if not res:
            raise RuntimeError("ezkl.gen_witness returned False")
        logger.info("gen_zk_proof: witness written to %s", self.witness_path)
        return self.witness_path

    def prove_witness(self) -> Path:
        res = ezkl.prove(
            witness=str(self.witness_path),
            model=str(self.compiled_path),
            pk_path=str(self.pk_path),
            proof_path=str(self.proof_path),
            srs_path=str(self.srs_path),
        )
        if not res:
            raise RuntimeError("ezkl.prove returned False")
        logger.info("gen_zk_proof: proof written to %s", self.proof_path)

        return self.proof_path

    # ── Optional: Verify ─────────────────────────────────────────────────────

    def verify_proof(self) -> bool:
        """
        Verify the most recently generated proof.

        Returns True if valid, raises RuntimeError if ezkl.verify fails.
        Useful for local sanity-checks; on-chain verification uses the VK
        exported via ``ezkl.create_evm_verifier``.
        """
        for required in [self.proof_path, self.settings_path, self.vk_path]:
            if not required.exists():
                raise FileNotFoundError(f"Required file not found: {required}")

        res = ezkl.verify(
            proof_path=str(self.proof_path),
            settings_path=str(self.settings_path),
            vk_path=str(self.vk_path),
            srs_path=str(self.srs_path),
        )
        if not res:
            raise RuntimeError("ezkl.verify returned False — proof is invalid")
        logger.info("verify_proof: proof at %s is VALID", self.proof_path)
        return True

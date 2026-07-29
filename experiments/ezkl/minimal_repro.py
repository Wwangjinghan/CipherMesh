"""One-process-per-run EZKL reproducer. Never import this from the API process."""
from __future__ import annotations

import argparse
import json
import math
import platform
import sys
import time
from pathlib import Path

import ezkl
import onnx
import torch
from torch import nn

from src.privacy.ezkl_worker_protocol import file_digest, utc_now
from src.privacy.zk_model import BollingerBandModel


class IdentityControl(nn.Module):
    def forward(self, value):
        return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=["identity", "bollinger", "business"], required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--scale", type=int)
    parser.add_argument("--logrows", type=int)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    steps = []
    started_all = time.perf_counter()
    exact_failure = None

    prices = [3.1 + .005 * math.sin(i) for i in range(19)] + [2.8]
    if args.case == "identity":
        model, sample = IdentityControl().eval(), torch.tensor([[1.0, 2.0]])
        names = ["output"]
    else:
        model = BollingerBandModel().eval()
        sample = torch.tensor([prices], dtype=torch.float32)
        names = ["signal", "upper", "middle", "lower", "bandwidth"]

    def step(name, callback):
        nonlocal exact_failure
        started = time.perf_counter()
        try:
            value = callback()
        except BaseException as exc:
            exact_failure = {
                "step": name, "type": f"{type(exc).__module__}.{type(exc).__name__}",
                "summary": str(exc)[:1000],
            }
            steps.append({
                "step": name, "status": "FAILED",
                "runtime_seconds": time.perf_counter() - started,
            })
            raise
        steps.append({
            "step": name, "status": "SUCCEEDED",
            "runtime_seconds": time.perf_counter() - started,
        })
        return value

    onnx_path = root / "model.onnx"
    settings = root / "settings.json"
    data = root / "input.json"
    compiled = root / "model.compiled"
    srs, pk, vk = root / "kzg.srs", root / "pk.key", root / "vk.key"
    witness, proof = root / "witness.json", root / "proof.json"
    status = "SUCCEEDED"
    exit_code = 0
    try:
        step("export_onnx", lambda: torch.onnx.export(
            torch.jit.trace(model, sample), (sample,), str(onnx_path),
            input_names=["input"], output_names=names, opset_version=18,
            dynamo=False,
        ))
        run_args = ezkl.PyRunArgs()
        run_args.input_visibility = "public"
        run_args.output_visibility = "public"
        run_args.param_visibility = "fixed"
        step("generate_settings", lambda: ezkl.gen_settings(
            model=str(onnx_path), output=str(settings), py_run_args=run_args,
        ))
        data.write_text(json.dumps({"input_data": [sample.tolist()[0]]}), encoding="utf-8")
        step("calibrate_settings", lambda: ezkl.calibrate_settings(
            data=str(data), model=str(onnx_path), settings=str(settings),
            target="resources", scales=[args.scale] if args.scale is not None else None,
            max_logrows=args.logrows,
        ))
        step("compile_circuit", lambda: ezkl.compile_circuit(
            model=str(onnx_path), compiled_circuit=str(compiled),
            settings_path=str(settings),
        ))
        selected = json.loads(settings.read_text(encoding="utf-8"))
        logrows = (
            selected.get("run_args", {}).get("logrows")
            or selected.get("logrows") or 17
        )
        step("get_srs", lambda: ezkl.gen_srs(str(srs), int(logrows)))
        step("setup", lambda: ezkl.setup(
            model=str(compiled), vk_path=str(vk), pk_path=str(pk),
            srs_path=str(srs),
        ))
        if args.full:
            step("generate_witness", lambda: ezkl.gen_witness(
                data=str(data), model=str(compiled), output=str(witness),
                vk_path=str(vk), srs_path=str(srs),
            ))
            step("prove", lambda: ezkl.prove(
                witness=str(witness), model=str(compiled), pk_path=str(pk),
                proof_path=str(proof), srs_path=str(srs),
            ))
            step("verify", lambda: ezkl.verify(
                proof_path=str(proof), settings_path=str(settings),
                vk_path=str(vk), srs_path=str(srs),
            ))
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as exc:
        status = "FAILED"
        exit_code = 86 if (
            type(exc).__module__ == "pyo3_runtime"
            and type(exc).__name__ == "PanicException"
        ) else 1
    finally:
        result = {
            "case": args.case, "changed_variable": "scale",
            "scale": args.scale, "logrows_override": args.logrows,
            "status": status, "exit_code": exit_code, "steps": steps,
            "failure": exact_failure,
            "runtime_seconds": time.perf_counter() - started_all,
            "environment": {
                "python": platform.python_version(),
                "ezkl": getattr(ezkl, "__version__", "unknown"),
                "torch": torch.__version__, "onnx": onnx.__version__,
                "platform": platform.platform(),
            },
            "model_shape": list(sample.shape),
            "input_range": [float(sample.min()), float(sample.max())],
            "artifact_sizes": {
                path.name: path.stat().st_size
                for path in (onnx_path, settings, compiled, srs, pk, vk, proof)
                if path.exists()
            },
            "artifact_digests": {
                path.name: file_digest(path)
                for path in (onnx_path, settings, compiled, srs, pk, vk, proof)
                if path.exists()
            },
            "completed_at": utc_now(),
        }
        (root / "result.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
        witness.unlink(missing_ok=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

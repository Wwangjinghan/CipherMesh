from __future__ import annotations

import json
import math
from pathlib import Path

import torch


def inspect(prices):
    x = torch.tensor([prices], dtype=torch.float64)
    middle = x.mean(dim=1)
    deviation = x - middle.unsqueeze(1)
    squared = deviation.square()
    variance = squared.mean(dim=1)
    std = variance.sqrt()
    upper, lower = middle + 2 * std, middle - 2 * std
    result = {
        "raw_prices": [float(x.min()), float(x.max())],
        "normalized_prices": [float(x.min() / 1000), float(x.max() / 1000)],
        "moving_average": [float(middle.min()), float(middle.max())],
        "deviation": [float(deviation.min()), float(deviation.max())],
        "squared_deviation": [float(squared.min()), float(squared.max())],
        "standard_deviation": [float(std.min()), float(std.max())],
        "upper_band": [float(upper.min()), float(upper.max())],
        "lower_band": [float(lower.min()), float(lower.max())],
        "decomposition_limit": {
            "base": 16384, "legs": 2, "exclusive_upper_bound": 16384 ** 2,
        },
        "fixed_point": {},
    }
    for scale in (5, 7, 9, 11, 13):
        factor = 2 ** scale
        max_input = float((x / 1000).abs().max() * factor)
        max_squared = float(((deviation / 1000) * factor).square().max())
        result["fixed_point"][str(scale)] = {
            "max_abs_input_integer": math.ceil(max_input),
            "max_squared_deviation_integer": math.ceil(max_squared),
        }
    return result


if __name__ == "__main__":
    prices = [3100 + 5 * math.sin(i) for i in range(19)] + [2800]
    target = Path(__file__).with_name("results") / "range_inspection.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(inspect(prices), indent=2), encoding="utf-8")
    print(target)

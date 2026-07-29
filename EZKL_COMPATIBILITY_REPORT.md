# CipherMesh EZKL Compatibility Report

日期：2026-07-29

## 状态

```text
EZKL_ISOLATION_STATUS = PASSED
REAL_EZKL_PROOF_STATUS = PASSED
```

## 锁定环境

- Windows 11 `10.0.26200`
- CPython `3.13.7`
- EZKL `23.0.5`
- PyTorch `2.9.1+cpu`
- ONNX `1.21.0`
- Pydantic `2.11.9`

Worker 依赖位于 `requirements-ezkl.txt`；应用关键版本约束位于
`constraints-app.txt`。没有修改系统 Python，也没有全局安装、卸载或升级包。

## 精确根因

最初的 setup panic 不是 Bollinger 模型专属：

1. Identity 控制模型也在 setup 产生
   `pyo3_runtime.PanicException: Result::unwrap() ... NotPresent`。
2. Scale 5、7、9 和自动 scale 均产生同一 setup panic。
3. EZKL v23.0.5 的 `src/execute.rs` 初始化 `EZKL_REPO_PATH` 时，在该变量缺失的
   情况下直接 unwrap `HOME`。
4. 当前 Windows Python 进程没有 `HOME`，因此触发 `NotPresent`。
5. 单独设置 Worker 专用 `EZKL_REPO_PATH` 后，Identity、Bollinger 和业务模型的
   setup 全部成功。

实现没有修改或伪造 `HOME`，而是让每个受控 Worker 使用 Artifact root 下的
`.ezkl` 目录。上游对应源码：
`https://github.com/zkonduit/ezkl/blob/v23.0.5/src/execute.rs`。

## 控制案例与实验矩阵

| Experiment | 唯一主要变化 | 结果 | 精确失败步骤 |
| --- | --- | --- | --- |
| identity-current | 无 | FAILED / exit 86 | setup / missing HOME fallback |
| identity-repo-path | 设置 EZKL_REPO_PATH | PASSED | 无 |
| bollinger-current | 无 | FAILED / exit 86 | setup / missing HOME fallback |
| bollinger-repo-path | 设置 EZKL_REPO_PATH | PASSED | 无 |
| bollinger-scale-5 | scale=5 | PASSED | 无 |
| bollinger-scale-7 | scale=7 | PASSED | 无 |
| bollinger-scale-9 | scale=9 | PASSED | 无 |
| business-current | 固定 Worker repository path | PASSED | 无 |

机器结果保存在 `experiments/ezkl/results/summary.jsonl` 和 `summary.csv`。

## 数值范围

业务输入原始范围为 `2800.0–3104.9530`，归一化后为 `2.8–3.104953`。
Python 分段检查得到：

- moving average：`3084.98385`
- standard deviation：`65.46997`
- lower/upper：`2954.04391 / 3215.92379`
- 最大原始 squared deviation：`81215.79468`
- base `16384`、legs `2` 的理论上界：`268435456`

Calibration 搜索中可见的最大失败整数为 `19337736029892`，约为理论上界的
`72038.68` 倍。它来自被 calibration 拒绝的候选 forward pass；EZKL 日志不暴露
首个超范围 ONNX tensor 名称，因此该内部 tensor 精确名称标记为 unavailable。
最终选中的 input/param scale 13 可以完成真实 setup/prove/verify，说明这些候选
decomposition 错误不是最终稳定配置的阻塞点。没有使用 clamp。

## 真实闭环与稳定性

真实顺序：

```text
ONNX export → settings → calibration → compile → SRS → setup
→ witness → prove → verify
```

单次分步复现：

- export：0.179s
- settings：0.025s
- calibration：0.390s
- compile：0.015s
- SRS：0.847s
- setup：0.983s
- witness：0.038s
- prove：1.402s
- verify：0.028s

包含一次性 Python Worker 启动和父进程校验的稳定性结果：

- setup：4.238s
- prove：5 次，mean 2.962s，p50 2.932s，p95 3.033s
- verify：5 次，mean 1.780s，p50 1.782s，p95 1.793s
- 连续成功率：5/5
- 输入：BUY、HOLD、SELL、BUY、HOLD
- 篡改 Proof：拒绝
- 并发 prove：2/2 完成，Proof digest 不同，无 bundle 覆盖
- 峰值内存：unavailable

主要制品大小：

- ONNX：2,068 bytes
- settings：2,516 bytes
- compiled circuit：6,878 bytes
- SRS：4,194,564 bytes
- PK：157,362,195 bytes
- VK：75,207 bytes
- Proof：约 24.2 KB

## 语义

Python Agent 与当前电路模型在明确 BUY、HOLD、SELL 输入上通过 parity 测试。
没有引入窄电路 v3；原 `ezkl-bb-v1` 在修复环境路径后已稳定运行，新增 v3 没有
技术依据。超出声明范围的输入被明确拒绝，不会静默 clamp。

## 限制

- 当前输入 visibility 为 public；本结果不声明隐藏原始价格。
- 当前 Bollinger 电路不在电路内部计算 Poseidon v2。Receipt 对 Witness commitment
  的绑定属于应用层协议绑定，不应描述为电路内密码学绑定。
- `torch.std(unbiased=False)` 与旧 Agent 的 sample standard deviation 存在已知
  定义差异；明显 BUY/HOLD/SELL 案例一致，但尚未建立密集边界 parity 数据集。
- 没有测试其他 Python/EZKL 历史版本，因为当前固定组合已通过，继续广泛搜索没有必要。
- 未测峰值内存、Linux、GPU、远程 SRS 或生产负载。

## 复现

```powershell
python -m experiments.ezkl.inspect_ranges
python -m experiments.ezkl.run_matrix
python -m experiments.ezkl.stability
pytest -q -m "ezkl" -p no:cacheprovider
```

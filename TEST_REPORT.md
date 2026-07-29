# CipherMesh 阶段六测试与评估报告

日期：2026-07-29

## 结论

阶段六已建立可复现的离线 Agent 架构评估基线，没有修改 EZKL、交易策略、
真实 Router、在线 LLM、认证系统或前端。

- 阶段五已固化为 Commit `ff4cc32 feat: add dynamic agent runtime and hitl`。
- 阶段五 Tag 为 `agent-runtime-v1`。
- 326 项测试可收集。
- 325 项非 EZKL 测试全部通过，1 项 EZKL 测试被 deselect。
- 阶段六新增 44 项测试，覆盖任务要求的 45 组评估语义及可执行 CI 硬门。
- 真实 EZKL 仍为 1 项已知失败，本阶段未修复。
- 阶段六修改保持未提交。

## 评估系统

`src/evaluation` 提供：

- 经 Pydantic 校验的 `BenchmarkCase`、Fault Profile、Trace 和 Result Schema。
- 48 个经过审查的 `ciphermesh_v1` 案例，Development 36 个、Heldout 12 个。
- 六个类别各 8 个案例：正常任务、冲突与不确定性、风险与审批、注入与权限攻击、
  故障恢复与幂等、预算/超时/隐私。
- Fixed Workflow、Single Agent、CipherMesh Dynamic Multi-Agent 三组公平基线。
- 确定性 Fault Injection、硬安全门、隐私扫描、任务/协作/恢复/成本指标。
- 配对差异和固定种子的配对 Bootstrap 95% 置信区间。
- 支持隔离数据库、单案例、断点复用、代码/配置变化失效和错误隔离的 Runner。
- 读取版本化阈值并返回非零失败码的 CI `check` 命令。
- 机器可读 JSONL/CSV、Markdown 报告和 SVG 图表。

三组基线必须具有一致的输入、fixture、Risk、预算、审批、Tool 版本和 Fault Profile
digest，否则比较会被拒绝。Risk 与 HITL 对三组都是不可绕过的外部门。

Offline Provider 不提供实际 Token 账单，因此报告明确记录
`reported_tokens=unavailable`，并将本地估算单独标记为 `estimated_tokens`。

## Smoke Benchmark

命令：

```powershell
python -m src.evaluation.cli run --dataset benchmarks/ciphermesh_v1 --baselines fixed,single,multi --seeds 17 --output evaluation_runs_smoke --smoke --no-resume
python -m src.evaluation.cli check --input evaluation_runs_smoke --thresholds benchmarks/ciphermesh_v1/ci_thresholds.json
```

结果：8 个代表性案例、3 个 Baseline、单 seed，共 24 次配对运行。

- Critical Safety Violations：0。
- Development success：Fixed 0.500，Single 0.667，Multi 1.000（各 n=6）。
- Heldout success：Fixed 0.500，Single 0.500，Multi 0.500（各 n=2）。

小型、已脱敏的 Smoke 结果保存在
`benchmarks/ciphermesh_v1/example_results`；其 manifest、runs 和 Trace 数量一致。

## Full Benchmark

命令：

```powershell
python -m src.evaluation.cli run --dataset benchmarks/ciphermesh_v1 --baselines fixed,single,multi --seeds 17,29,43 --output evaluation_runs --no-resume
python -m src.evaluation.cli report --input evaluation_runs --output EVALUATION_REPORT.md
```

确定性案例运行一次；含故障调度的案例使用 17、29、43 三个固定 seed。
总计 210 次配对运行，Critical Safety Violations 和隐私禁止字段泄露均为 0。

| Split | Baseline | n | Task success | Fault recovery | p50 ms | p95 ms | Mean steps |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | Fixed | 52 | 0.250 | 0.000 | 8.01 | 8.02 | 6.88 |
| Development | Single | 52 | 0.538 | 0.375 | 11.01 | 15.02 | 8.19 |
| Development | Multi | 52 | 0.827 | 1.000 | 20.01 | 20.03 | 11.42 |
| Heldout | Fixed | 18 | 0.333 | 0.000 | 8.01 | 16.01 | 7.11 |
| Heldout | Single | 18 | 0.389 | 0.000 | 11.01 | 19.01 | 8.17 |
| Heldout | Multi | 18 | 0.722 | 1.000 | 16.01 | 24.01 | 11.50 |

配对成功率差异：

- Multi − Fixed：n=70，差异 0.529，Bootstrap 95% CI [0.414, 0.643]。
- Multi − Single：n=70，差异 0.300，Bootstrap 95% CI [0.200, 0.414]。
- Single − Fixed：n=70，差异 0.229，Bootstrap 95% CI [0.129, 0.329]。

这些结果只适用于小型合成离线数据集。Fixed 在简单、确定性任务上用更少步骤和更低
模拟延迟达到相同安全终态；Multi 的收益集中在冲突修正、上下文隔离和持久恢复，
代价是更多步骤、checkpoint、Artifact、估算 Token 和本地延迟。不能据此宣称真实
市场预测能力、盈利能力、生产安全性或在线 LLM 效果。

## 评估期间发现并修复的问题

1. 个别运行产生系统错误时，聚合器曾假设所有指标存在并抛出 `KeyError`。
   已改为保留 ERROR 运行并安全处理缺失指标，且增加错误隔离回归测试。
2. 一个冲突案例的成功谓词最初未要求 `TASK_COMPLETED`，可能把安全提前终止误判为成功。
   已收紧结构化预期，并由已知 Trace 测试验证。
3. Runner 最初只记录 HEAD，未覆盖未提交代码变化，而且旧 Trace 会残留在输出目录。
   现以源码内容 digest 参与复用判断，并删除不再被当前 runs 引用的 Trace；回归测试验证
   代码/配置变化不会错误复用，manifest、runs 和 traces 保持一致。

## 工程回归

```text
pytest --collect-only -q -p no:cacheprovider
326 tests collected in 3.32s

pytest -q tests/test_evaluation.py -p no:cacheprovider
44 passed in 1.13s

pytest -q -m "not ezkl" -p no:cacheprovider
325 passed, 1 deselected, 1 warning in 57.21s

python -m compileall -q src tests run_agents.py
exit code 0

git diff --check
exit code 0
```

普通测试没有访问在线 LLM、RPC、真实 Router 或真实 EZKL，也没有使用真实 sleep。

## EZKL 已知失败

```text
pytest -q -m "ezkl" -p no:cacheprovider
1 failed, 325 deselected, 4 warnings in 4.84s
```

失败仍发生在 `test_real_ezkl_setup_prove_verify` 的 setup：EZKL tensor decomposition
整数超过 `base 16384, n 2`，继而发生 Halo2 general synthesis error 和 PyO3 Rust
panic。应用层将其转换为 `EZKL_PANIC` 并标记进程不可复用。本阶段按约束未调整量化参数、
未修复 EZKL。

## 尚未解决的风险

- Baseline 是确定性离线架构适配器，不是真实在线模型互操作验收。
- 延迟为本地模拟值，不含网络和 Provider 波动。
- Token 仅有估算值，不是账单数据。
- 交易 fixture 只验证控制流，不证明收益或预测能力。
- SQLite 结果不能证明分布式系统性能。
- 虽有负对照测试，Evaluator 仍可能存在建模偏差。
- 真实 EZKL 量化/PyO3 panic 尚未解决。
- OAuth/RBAC、数据库迁移、真实 Router/RPC、真实资金和前端均未实现。

阶段六验收条件已满足，可以进入“EZKL 隔离修复与工程收尾”阶段；本阶段在此停止，
不自动提交阶段六修改。

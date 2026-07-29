# CipherMesh 阶段七测试与 EZKL 报告

日期：2026-07-29

## 状态

```text
EZKL_ISOLATION_STATUS = PASSED
REAL_EZKL_PROOF_STATUS = PASSED
```

阶段六已固化：

- Commit：`e05cff5 test: add agent benchmark and baseline evaluation`
- Tag：`agent-evaluation-v1`

阶段七实现一次性 EZKL Worker、版本化协议、Artifact Manifest、panic/timeout
隔离、原子制品晋升、Production fail-closed、最小复现、范围诊断、单变量矩阵和真实
稳定性测试。阶段七修改保持未提交。

## 根因与修复

EZKL v23.0.5 在 `EZKL_REPO_PATH` 缺失时回退到 `HOME` 并直接 unwrap。当前
Windows 进程没有 `HOME`，因此即使 Identity 模型也在 setup 产生
`PanicException(NotPresent)`。Worker 现在设置专用 `EZKL_REPO_PATH`，没有修改
`HOME`。

Calibration 日志中的 decomposition 超范围来自被拒绝的候选参数，不是最终 setup
panic 的直接原因。自动选择的 scale 13 已真实完成 setup、witness、prove 和 verify。
没有 clamp，没有修改交易逻辑，也没有新增窄电路 v3。

## 真实稳定性

- setup：4.238s（包含 Worker 启动）
- prove：5/5，mean 2.962s，p50 2.932s，p95 3.033s
- verify：5/5，mean 1.780s，p50 1.782s，p95 1.793s
- 输入覆盖：BUY、HOLD、SELL
- 篡改 Proof：拒绝
- 并发 prove：2/2，未覆盖 bundle
- Proof：约 24.2 KB
- PK：157,362,195 bytes
- 峰值内存：unavailable

## 安全边界

Agent API 和 Provider 不再直接执行 EZKL setup/prove/verify。Worker 使用固定模块、
`shell=False`、受控 Python、JSON 文件引用、独立临时目录和长度受限的脱敏 stderr。
失败不会降级到 Fixture/Mock，半成品不会晋升为合法 bundle。

当前电路证明 Bollinger 计算，但不在电路内计算 Poseidon v2。Receipt 中的
Witness commitment 属于应用层绑定，不能称为电路级绑定。输入 visibility 当前为
public，不能宣称隐藏价格。

## 报告

- `EZKL_ISOLATION_REPORT.md`
- `EZKL_COMPATIBILITY_REPORT.md`
- `ZK_THREAT_MODEL.md`

## 最终回归

```text
pytest --collect-only -q -p no:cacheprovider
347 tests collected in 3.25s

pytest -q -m "not ezkl" -p no:cacheprovider
346 passed, 1 deselected, 1 warning in 57.41s

python -m compileall -q src tests experiments run_agents.py
exit code 0

git diff --check
exit code 0

pytest -q -m "ezkl" -p no:cacheprovider
1 passed, 346 deselected, 1 warning in 33.30s
```

阶段六原有 325 项非 EZKL 测试无回归；阶段七新增 21 项非 EZKL 测试。普通测试
不执行真实 EZKL，不访问在线 LLM、RPC 或真实 Router。阶段七修改未提交。

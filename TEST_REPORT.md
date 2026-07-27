# CipherMesh 阶段二测试与工程基线报告

更新时间：2026-07-27

## 1. Git 基线

阶段一基线已固化：

```text
commit 6f0c162
test: establish non-ezkl baseline

tag baseline-non-ezkl-v1
```

提交前执行了 `git status`、`git diff`、`git diff --check`、忽略文件检查
和敏感文件名/内容扫描。`.env`、私钥、数据库、缓存、EZKL/PyTorch 大型
制品均未进入提交。

## 2. Provider 架构

统一 contract 位于 `src/privacy/proof_provider.py`：

- `ProofRequest`
- `ProofReceipt`
- `VerificationContext`
- `VerificationResult`
- `ProviderHealth`
- `ProofProvider`
- `ProofProviderError`

业务层只依赖上述 contract，不直接依赖 EZKL、PyO3 或 Rust 异常。

### EZKLProofProvider

封装现有 `EzklManager`，未修改量化、calibration、decomposition 或电路参数。

当前运行时实测：

```text
pyo3_runtime.PanicException
  -> BaseException
  -> object
```

它不继承 `Exception`。适配层仅对
`module=pyo3_runtime, name=PanicException` 做精确转换，其他
`BaseException`（包括 `KeyboardInterrupt` 和 `SystemExit`）原样重新抛出。

EZKL panic 被转换为：

```text
provider=ezkl
error_code=EZKL_PANIC
metadata.process_reusable=false
```

真实 EZKL 后续应放入独立 worker/subprocess。本阶段没有实现 worker。

### FixtureProofProvider

用于 test/CI 和普通 E2E。固定 fixtures：

- `src/privacy/fixtures/valid_v1.json`
- `src/privacy/fixtures/invalid_v1.json`

Fixture 包含版本、用途说明、算法和 proof digest。Provider 使用规范化字段
生成测试专用认证值，并校验：

- proof 正文及 digest
- public inputs
- witness commitment
- task/order ID
- nonce 与 nonce replay
- model/circuit version
- created/expiry binding

因此它不是无条件返回 `True` 的 Mock。

### MockProofProvider

仅 development 允许，receipt 和 verification metadata 均标记：

```text
mock=true
security=none
```

它不参与安全性验收。

## 3. Provider 选择与 fail-closed

环境变量：

```text
APP_ENV=development|test|production
PROOF_PROVIDER=ezkl|fixture|mock
ZK_WORK_DIR=...
```

允许矩阵：

| APP_ENV | 允许 Provider |
|---|---|
| development | ezkl、fixture、mock |
| test | ezkl、fixture |
| production | ezkl |

Production 行为：

- Mock：`PROVIDER_FORBIDDEN`
- Fixture：`PROVIDER_FORBIDDEN`
- 未显式配置 `ZK_WORK_DIR`：`EZKL_CONFIG_MISSING`
- EZKL 制品缺失：`PROVIDER_UNHEALTHY`
- proof/binding 缺失：HTTP 422
- proof 无效、过期、重放或绑定不匹配：HTTP 403
- provider 配置错误：HTTP 503 或应用 startup 失败

Layer 2 已删除“没有 ZK 配置就跳过验证”的路径。Layer 1 生成 proof 失败时
也不会发出无 proof 订单。

## 4. Witness reason 边界

Witness 公开结构不再保存自由文本 `signal_reason`，而是保存：

- `reason_code`：稳定的机器可验证标识。
- `evidence_refs`：规范化、排序后的证据引用。
- `signal_reason_digest`：NFKC、空白归一化、casefold 后文本的 Poseidon 摘要。

自由文本不进入 public Witness、public inputs 或 Proof Receipt。

当前 Alpha 的 `signal_reason` 来自确定性布林带策略，因此订单本地
`meta.signal_reason` 暂时保留用于开发显示。未来接入 LLM 时，该字段必须
视为私有展示数据，不允许放入公开 receipt、proof input 或日志，也不保存或
要求 Chain-of-Thought。

## 5. E2E 顺序依赖处理

原 class 共享状态已删除：

- `_proofs`
- `_intents`
- `_batch_result`
- `_mixed`
- `_net`

当前 E2E 使用函数级 fixtures/factories：

- `fixture_provider`
- `intent_factory`
- `valid_intents`
- `batch_result`
- `stealth_bundle`

每个数据库测试使用独立 `tmp_path` 数据库；碎单与噪音使用固定随机种子；
dispatch 时间使用历史基准时间，不产生真实等待。

每项测试可以单独运行，也已用逆序节点组合验证。

## 6. 测试环境

| 组件 | 版本 |
|---|---|
| OS | Windows 11 `10.0.26200` |
| Python | 3.13.7 |
| pytest | 9.0.3 |
| ezkl | 23.0.5 |
| PyTorch | 2.9.1+cpu |
| ONNX | 1.21.0 |
| Pydantic | 2.11.9 |
| FastAPI | 0.136.0 |
| SQLAlchemy | 2.0.43 |

## 7. 实际命令与结果

### 收集

```powershell
pytest --collect-only -q -p no:cacheprovider
```

```text
173 tests collected in 2.98s
```

### 普通 CI / 非 EZKL

```powershell
pytest -q -m "not ezkl" -p no:cacheprovider
```

```text
172 passed, 1 deselected, 1 warning in 9.92s
```

命令正常退出，未进入 `ezkl.setup()` 或 `ezkl.prove()`，没有 Rust panic。

### 阶段一回归集合

```powershell
pytest tests/layer1 tests/test_full_loop.py -q -p no:cacheprovider
```

```text
139 passed in 9.38s
```

阶段一原有 134 项没有回归；新增 5 项 reason 隐私/完整性测试。

### Fixture E2E

```powershell
pytest tests/integration/test_cipher_mesh_e2e.py -q -p no:cacheprovider
```

```text
10 passed, 1 warning in 2.64s
```

### 单节点 E2E

```powershell
pytest -q -p no:cacheprovider tests/integration/test_cipher_mesh_e2e.py::test_layer3_dispatch_is_independent
```

```text
1 passed, 1 warning in 2.60s
```

### 逆序节点组合

```text
test_e2e_summary_can_be_written_without_shared_state
test_layer3_dispatch_is_independent
test_crash_recovery_is_independent
test_batch_auction_is_independent
test_fixture_proof_gate_accepts_bound_receipt
```

```text
5 passed, 1 warning in 2.63s
```

### 真实 EZKL

```powershell
pytest -q -m "ezkl" -p no:cacheprovider
```

真实根错误仍为：

```text
tensor decomposition error:
integer ... is too large to be represented by base 16384 and n 2

ProofProviderError:
ezkl:EZKL_PANIC:
setup triggered a PyO3 Rust panic; the current process must be treated as unsafe
```

该测试明确失败，没有 skip 或伪装为 pass。最近一次运行能够正常返回失败码，
没有再次出现 pytest 摘要后永久挂起。

```text
1 failed, 172 deselected, 4 warnings in 4.42s
```

## 8. 测试数量变化

阶段一：144 项。

阶段二：173 项，增加 29 项：

- 23 项 Provider、绑定、配置、malformed receipt 和 panic 转换测试。
- 5 项 reason 规范化、摘要、篡改和隐私边界测试。
- 1 项独立真实 EZKL provider 测试。

原 10 项顺序依赖 E2E 被替换为 10 项独立 Fixture E2E，数量净变化为 0。

## 9. 尚未解决的风险

1. 真实 EZKL decomposition/量化问题尚未修复。
2. PyO3 panic 后当前 Python 进程应视为不可安全复用。
3. EZKL 尚未迁移到独立 worker/subprocess。
4. `requirements.txt` 仍未锁定完整依赖版本。
5. `meta.signal_reason` 当前仅适用于确定性策略的本地展示；接入 LLM 前需
   进一步隔离日志和存储边界。
6. Fixture provider 是 CI 信任替身，不提供生产密码学安全。

## 10. 阶段判定

本阶段验收通过：

- 普通 CI 全绿且不触发真实 EZKL。
- Provider contract 已统一。
- Production proof 路径 fail closed。
- E2E 不再依赖测试顺序。
- Fixture Proof 能支持下一阶段开发。
- 未修改 EZKL 参数、未接入 Layer 2 → Layer 3、未重构 Agent 角色。

可以进入“三层主链路接线”阶段，但真实生产发布仍被 EZKL 量化问题和
进程隔离问题阻塞。

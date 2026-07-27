# CipherMesh 测试基线报告

更新时间：2026-07-27
适用范围：当前工作区 `F:\CipherMesh`

## 1. 结论

当前工程已经恢复可收集、可重复运行的非 EZKL 基线：

- `pytest --collect-only`：成功收集 144 项，无收集错误。
- 非 EZKL 基础测试：134 项全部通过。
- Poseidon v2 Witness 聚焦测试：35 项全部通过。
- 完整测试：134 项通过；EZKL 集成路径出现 3 个错误，并引发 7 个后续连锁失败。

旧报告中的 SHA-256 Witness 通过数量已删除，因为它无法由当前
Poseidon v2 代码复现。

## 2. 测试环境

| 组件 | 实际版本 |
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

项目当前没有 `pytest.ini`、`pyproject.toml`、`tox.ini` 或 `conftest.py`；
测试分类通过显式路径完成。

## 3. 实际执行命令与结果

### 3.1 测试收集

```powershell
pytest --collect-only -q -p no:cacheprovider
```

结果：

```text
144 tests collected in 3.28s
```

状态：通过，无 ImportError、无收集失败。

### 3.2 Poseidon v2 Witness 聚焦测试

```powershell
pytest tests/layer1/test_witness.py -q -p no:cacheprovider
```

结果：

```text
35 passed in 1.45s
```

覆盖内容：

- 同一语义输入及不同关键字插入顺序生成相同承诺。
- 整数和等值浮点价格表示生成相同价格承诺。
- 价格、数量、signal reason、risk cap 改变后对应承诺改变。
- 价格承诺、决策承诺和 Witness 完整性承诺可独立重算并相互对应。
- 决策篡改会改变 decision hash，并沿承诺链改变 witness hash。
- 缺失字段、非法类型、空序列、NaN、Infinity、负值、非法枚举、
  错误布林带顺序和超出 BN-254 字段范围的数值会被拒绝。
- Poseidon 摘要按 32 字节小端字段元素导出。

### 3.3 非 EZKL 基础测试

```powershell
pytest tests/layer1 tests/test_full_loop.py -q -p no:cacheprovider
```

结果：

```text
134 passed in 9.36s
```

状态：全部通过。

这里的 Agent/Orchestrator 单元测试只替换 EZKL prover 边界，仍执行真实的
Miner、Alpha、Risk、Orchestrator、Witness、Layer 2 撮合和账本逻辑。
EZKL setup/prove/verify 只在集成套件中执行，避免平台相关 prover 状态污染
普通单元测试。

### 3.4 完整测试

```powershell
pytest -q -p no:cacheprovider
```

pytest 已输出的结果摘要：

```text
7 failed, 134 passed, 4 warnings, 3 errors in 14.07s
```

pytest 输出摘要后，进程未正常退出；外层命令在 180 秒达到超时并返回
exit code 124。该挂起只在 EZKL Rust panic 后出现。

## 4. 失败分类

### 4.1 单元测试失败

无。

非 EZKL 基础套件为 `134 passed, 0 failed, 0 errors`。

### 4.2 EZKL 环境/量化根失败

首个根错误：

```text
tests/integration/test_cipher_mesh_e2e.py::TestCipherMeshE2E::
test_01_zk_setup_artifacts_exist
```

失败位置：

```text
src/privacy/ezkl_manager.py:331
ezkl.setup(...)
```

关键日志：

```text
[tensor] decomposition error:
integer ... is too large to be represented by base 16384 and n 2

pyo3_runtime.PanicException:
called `Result::unwrap()` on an `Err` value: NotPresent
```

根据本阶段约束，未修改 EZKL 量化、电路、校准或 setup 实现。

同一 module-scoped fixture 后续再次进入 EZKL 时，Rust 后端返回：

```text
pyo3_runtime.PanicException: Once panicked
```

因此以下两项也记录为同一根因的 EZKL 错误，而不是独立业务失败：

- `test_02_generate_zk_proofs_for_intents`
- `test_04_zk_proof_verification_gate`

### 4.3 前序状态缺失造成的连锁失败

以下 7 项没有到达各自核心断言。它们依赖前序测试在 class 属性中写入
`_proofs`、`_intents`、`_batch_result`、`_mixed` 或 `_net`；ZK setup
失败后这些状态未创建：

- `test_03_submit_intents_to_batch_engine`
- `test_05_batch_auction_clearing`
- `test_06_ledger_persist_and_rehydrate`
- `test_06b_crash_recovery`
- `test_07_layer3_shred_and_noise`
- `test_08_layer3_dispatch`
- `test_09_write_report`

典型异常：

```text
AttributeError: type object 'TestCipherMeshE2E' has no attribute '_intents'
```

这些结果不能解释为 Layer 2、账本或 Layer 3 的独立功能失败，也不能解释为
它们已通过；当前顺序依赖式 E2E 在 ZK 前置阶段失败后无法继续验证下游。

### 4.4 警告

完整测试产生 4 个警告：

- `websockets.legacy` 弃用警告。
- PyTorch legacy TorchScript ONNX exporter 弃用警告。
- Torch ONNX 工具内部弃用警告。
- ONNX 导出输入签名 UserWarning。

这些警告没有导致非 EZKL 基础测试失败。

## 5. Witness v2 当前契约

- 版本：`2.0.0`
- 哈希：EZKL Poseidon / BN-254
- 输入编码：32 字节小端字段元素
- 公共字段向量：21 个整数
  - 8 个 market 字段
  - 5 个 risk 字段
  - 6 个 decision 字段
  - 2 个 Poseidon commitment 字段

`generate_witness()` 现在在编码前执行运行时校验。TypedDict 仍用于静态结构
描述，但非法运行时输入不会再依赖底层 `round()`、`to_bytes()` 或 EZKL
抛出不稳定异常。

## 6. Git 与制品基线

当前目录已初始化为空 Git 仓库，尚未创建提交。

`.gitignore` 已验证会忽略：

- `.env` 和其他非示例环境文件。
- `*.key`、PEM、keystore、wallet 文件。
- SQLite/DB 文件。
- Python、pytest 和类型检查缓存。
- `zk_artifacts/`、ONNX、compiled、PyTorch checkpoint、SRS、proof、
  witness 和 calibration 制品。
- Node 依赖及常见前端构建目录。

`.env.example`、Python 源码、测试和文档仍可被版本控制。

## 7. 尚未解决

1. EZKL 的 decomposition/量化范围问题。
2. EZKL Rust panic 后测试进程不能正常退出。
3. E2E 使用顺序依赖的 class 属性；ZK 前置失败时，下游只能产生连锁失败，
   不能独立报告 Layer 2/Layer 3 状态。
4. `requirements.txt` 使用宽泛下限，尚未形成锁定的可复现依赖集合。

其中第 1、2 项明确不在本阶段修复范围；第 3 项若调整需要重构 E2E fixture，
本阶段也未扩大修改范围。

## 8. 基线判定

满足：

- 测试可完整收集。
- 非 EZKL 基础测试可完整执行并全部通过。
- Poseidon v2 正常、篡改和非法输入测试齐备。
- 当前失败已按根因和连锁影响分类。

未满足：

- 完整 E2E 绿灯。
- EZKL setup/prove/verify 的可重复运行。

因此当前状态可以作为“非 EZKL 工程基线”，但在修复并验证 EZKL
量化问题前，不应进入依赖完整 ZK 闭环的下一阶段。

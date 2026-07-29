# CipherMesh EZKL Isolation Report

日期：2026-07-29

```text
EZKL_ISOLATION_STATUS = PASSED
REAL_EZKL_PROOF_STATUS = PASSED
```

## 架构

Agent API、Layer 1 和 Layer 2 只调用 `EZKLProofProvider`。真实操作由
`EzklWorkerClient` 通过以下固定命令启动一次性进程：

```text
受控 Python -m src.privacy.ezkl_worker --request <临时JSON> --response <临时JSON>
```

调用使用参数数组、`shell=False`、固定模块名和受控解释器。Witness、价格、Proof
和密钥均不进入命令行。每个请求创建独立临时目录，Worker 完成一个请求后退出。
Fixture 和 Mock Provider 不启动 Worker。

## 协议

请求 Schema 版本为 `1.0`，operation 白名单为 `HEALTH`、`SETUP`、`PROVE`、
`VERIFY`、`FULL_PIPELINE`。请求绑定 request/model/circuit、manifest 或安全输入引用、
输出目录、timeout 和规范化 request digest。

响应包含 request ID、状态、operation、起止时间、退出分类、制品引用、Proof digest、
验证结果、错误码、Worker 环境 digest 和逐步执行结果。响应不包含 Witness 明文。

错误分类包括：

- `EZKL_WORKER_TIMEOUT`
- `EZKL_WORKER_PANIC`
- `EZKL_WORKER_CRASH`
- `EZKL_WORKER_INVALID_REQUEST`
- `EZKL_ARTIFACT_MISMATCH`
- `EZKL_SETUP_FAILED`
- `EZKL_PROVE_FAILED`
- `EZKL_VERIFY_FAILED`
- `EZKL_OUTPUT_MISSING`

## Panic、超时和清理

Worker 只精确识别 `pyo3_runtime.PanicException`；`KeyboardInterrupt` 和
`SystemExit` 不会被通用捕获掩盖。panic Worker 随即退出，父进程仅接收结构化失败。
`subprocess.run(..., timeout=...)` 在超时时终止并等待子进程；当前 Worker 不创建后代
进程。stderr 最多保留 2048 字符并脱敏 API key、secret、private key 和 Windows
用户名路径。

临时 Witness、输入和半成品位于单请求目录。失败或超时时由父进程的
`TemporaryDirectory` 清理；只有摘要和文件集全部通过验证后，setup 制品才会原子
晋升至版本目录。模拟 panic 后 Fixture Provider、Alpha Agent 和下一次 Worker 请求
均继续成功。测试后没有发现残留请求目录或孤立 Worker。

## 原子制品

真实 bundle 使用版本化 Manifest，绑定 ONNX、settings、compiled circuit、SRS、
PK、VK、输入 shape、Poseidon/Witness schema、依赖版本、平台、scale、logrows、
calibration、代码 commit 和 manifest digest。

晋升过程使用同版本锁、过期锁恢复、文件存在/大小/摘要验证和 `os.replace`。失败不会
覆盖既有 bundle；同版本不同内容被拒绝；并发晋升最多一个成功，最终 bundle 必须再次
通过完整校验。Manifest digest 是 SHA-256 完整性摘要，不是数字签名。

## Production fail closed

Production 只允许 `ezkl` Provider，并要求显式 Worker、Artifact 和 Manifest 配置。
Worker panic、timeout、无效 Manifest、缺失输出或验证失败均返回结构化失败，不会自动
降级到 Fixture 或 Mock。Proof 验证也在新的独立 Worker 中运行。

## 测试结果

- Worker/Provider 普通测试覆盖协议、digest、路径、panic、timeout、响应损坏、
  stderr 脱敏、清理、Manifest、并发晋升、Provider fail-closed 和 Receipt 元数据。
- 真实 Worker 测试：一次 setup，连续 5 次 prove/verify，全部通过。
- panic 最小复现退出码 86 后，父进程继续完成普通测试和真实 Worker 流程。

## 安全边界

该隔离防止已知 PyO3/Rust panic 污染长期 Agent API 进程。它不修复 EZKL/Rust
内部缺陷，也不声明 Worker 输出在密码学之外可信；父进程仍必须校验 Manifest、
Proof digest、版本和验证结果。

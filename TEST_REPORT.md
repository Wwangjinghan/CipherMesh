# CipherMesh 阶段五测试与工程报告

日期：2026-07-29

## 结论

阶段五已完成受约束的动态 LangGraph Agent 运行时、持久化 HITL、checkpoint
恢复、节点执行 Journal、原子预算和任务事件流。

- 282 项测试可收集。
- 281 项非 EZKL 测试全部通过。
- 阶段五新增 42 项测试，通过参数化和组合断言覆盖任务要求的 62 项语义。
- 阶段四原有 239 项非 EZKL 测试没有回归。
- 真实 EZKL 仍为 1 项已知失败，本阶段未修改。
- 阶段五修改保持未提交。

阶段四已成功固化：

- Commit：`5ce34a9 feat: add heterogeneous agent protocol and rag`
- Tag：`agent-protocol-v1`

## LangGraph 审计

实际安装版本：

- `langgraph==1.1.9`
- `langgraph-checkpoint==4.0.2`
- `langgraph-prebuilt==1.0.10`
- `langgraph-sdk==0.3.13`

现有 `src/agents` 是固定的 Miner → Alpha → Risk → Orchestrator 图；
`src/layer1_perception` 只有末端条件退出。两者都使用当前 `StateGraph` API，
但阶段五之前均未传入 checkpointer。阶段四固定协作函数也不是可恢复 Graph。

副作用集中在 Proof 生成、Layer 2 Intent 提交、Settlement/Outbox 和 Layer 3
Worker。阶段五为这些步骤增加审批守卫、持久 checkpoint 和节点 Journal，同时
继续依赖阶段三已验证的下游幂等键。

## 动态 Graph 与 CipherMeshState

新运行时位于 `src/agent_runtime`，推荐入口为 `DynamicAgentRuntime`。Graph
使用真正的条件边：Supervisor 先产生结构化决策，再路由至对应枚举节点，每次
节点完成后结束本次 Graph tick，由持久状态决定下一 tick。

`CipherMeshState` 为 Pydantic 版本化模型，包含：

- task/trace/thread ID，且 `thread_id == task_id`。
- TaskSpec 安全快照、当前状态/节点和允许动作。
- Market、Research、Signal、Risk、ProposedIntent 等 Artifact ID。
- Constraint、Approval、Proof receipt、Settlement、Job 和最终 Receipt 引用。
- step/replan/research retry/quant recheck/risk revision/tool/token 计数。
- 结构化错误历史、事件序号、创建/更新时间和 deadline。

State 只保存 JSON 可序列化的小型字段和引用，不保存 Session、LLM Client、
Router/Tool 对象、API Key、Witness 明文、Proof 正文、私有语料、完整风险规则、
完整 Prompt 或 Chain-of-Thought。未知 State Schema 以
`CHECKPOINT_INCOMPATIBLE` 失败。

## 状态机

支持状态：

```text
CREATED, RUNNING, REPLANNING, WAITING_APPROVAL, APPROVED,
REJECTED, EXPIRED, CANCELLED, SUCCEEDED, SUCCEEDED_NO_ACTION,
FAILED, BUDGET_EXHAUSTED, STEP_LIMIT_REACHED
```

转换由显式 allowlist 验证。关键约束：

- `WAITING_APPROVAL` 不能直接进入 `SUCCEEDED`。
- `REJECTED`、`EXPIRED`、`CANCELLED`、成功/失败状态均为终态。
- 终态 resume 返回 `TASK_ALREADY_TERMINAL`，不会重新置为 RUNNING。
- HOLD 进入 `SUCCEEDED_NO_ACTION`。
- Risk 或 Human 拒绝进入 `REJECTED`。
- deadline、预算和不可恢复校验失败进入对应持久终态。
- BUY/SELL 没有有效审批时不能进入 Proof 或 Intent 节点。

非法转换使用稳定错误码，包括 `INVALID_STATE_TRANSITION`、
`TASK_ALREADY_TERMINAL`、`TASK_EXPIRED`、`APPROVAL_REQUIRED`、
`APPROVAL_DIGEST_MISMATCH`、`STEP_LIMIT_REACHED`、`BUDGET_EXHAUSTED`
和 `CHECKPOINT_INCOMPATIBLE`。

## Supervisor Planner 和动态分支

Planner 只能选择 `SupervisorAction` 枚举：

```text
FETCH_MARKET, RUN_RESEARCH, RETRY_RESEARCH, RUN_QUANT,
RECHECK_QUANT, RESOLVE_CONFLICT, RUN_RISK, APPLY_RISK_REVISION,
REQUEST_APPROVAL, GENERATE_PROOF, SUBMIT_INTENT, SETTLE_EXECUTION,
WAIT, TERMINATE_NO_ACTION, TERMINATE_REJECTED, TERMINATE_FAILED
```

提供确定性 Offline Planner 和可替换的 LLM Planner 边界。LLM 输出必须通过
`SupervisorDecision` Schema，并再次与 Graph 提供的 `allowed_actions` 求交；
未知动作或非白名单动作分别以 `PLANNER_OUTPUT_INVALID` 或
`PLANNER_ACTION_DENIED` 拒绝。Planner 不能生成工具名、修改 Manifest/Task/
Constraint 或提升权限。

实际分支包括：

- HOLD：Quant 后直接 `TERMINATE_NO_ACTION`。
- Research 不足：有界 `RETRY_RESEARCH`；达到上限后按配置 FAIL 或记录后降级
  为纯 Quant，禁止无限循环。
- Research/Quant 冲突：进入 `REPLANNING`，可补充 Research 或
  `RECHECK_QUANT`；受 max replans 和 max quant rechecks 限制。
- Risk 修改：以批准后的 side、quantity 和 slippage 创建新的严格
  `intent.proposed` Artifact，再生成 ApprovalRequest。
- Risk 拒绝：直接终止，不创建 Approval、Proof、Intent 或执行任务。

没有实现开放式 ReAct、无限自由规划、万能 Critic 或动态创建工具。

## 持久化 HITL

新增表：

- `approval_requests`
- `approval_events`

ApprovalRequest 绑定 task/trace/thread、ProposedIntent、Signal、Risk、
Constraint、状态、版本、申请/解决人和有效期。状态支持 PENDING、APPROVED、
REJECTED、EXPIRED、CANCELLED 和 SUPERSEDED。

Approval Digest 规范化绑定：

- task ID 和完整 ProposedIntent 字段。
- Signal/Risk Artifact digest。
- ConstraintCapsule digest。
- side、quantity、max slippage、expiry 和 schema version。

审批的是精确计划，不是模糊授权。任何绑定字段变化都会造成
`APPROVAL_DIGEST_MISMATCH`；新计划创建新请求并将旧请求设为 SUPERSEDED。
相同 operator 的相同决定可幂等重放；冲突决定或旧 version 被拒绝。并发批准/
拒绝由条件 UPDATE 保证只有一个成功。

`OperatorAuthorizer` 是明确认证边界。Test/Development 只允许显式测试
operator；Production 没有 `APPROVAL_OPERATOR_IDS` 时 fail closed，不允许匿名
审批。operator、时间、决定和 reason code 写入审计。

API：

```text
POST /agent/tasks
GET  /agent/tasks/{task_id}
GET  /agent/tasks/{task_id}/events
GET  /agent/tasks/{task_id}/approval
POST /agent/tasks/{task_id}/approval
POST /agent/tasks/{task_id}/cancel
POST /agent/tasks/{task_id}/resume
```

冲突返回 HTTP 409，未认证/未授权返回 403。API 不接受客户端提交完整 State，
resume 只读取服务器持久 checkpoint。

## Checkpoint、暂停与恢复

阶段五适配 LangGraph 1.1 的 `BaseCheckpointSaver`，实现
`SqliteLangGraphSaver`，持久化：

- `langgraph_checkpoints`
- `langgraph_checkpoint_writes`

同时 `agent_checkpoints` 保存经过 Schema 和摘要验证的业务 State 快照。进入
WAITING_APPROVAL 前先保存 checkpoint；每个关键节点后再次保存。checkpoint
失败会中断当前 tick，不能进入下一个副作用节点。

恢复时重新验证：

- Task deadline 和终态。
- Approval 状态与有效期。
- Artifact 内容完整性。
- ConstraintCapsule 完整性与有效期。
- 持久预算。

职责严格区分：

- LangGraph checkpoint：短期运行状态与 channel writes。
- Artifact Store：可审计中间结果和来源链。
- AgentRun/ToolInvocation：Agent 和工具执行记录。
- Agent Event Log：控制面时间线。
- Layer 2 生命周期表：交易、Settlement、Outbox 和执行状态。

这些存储不被称为长期 Memory。

## 节点 Journal 与幂等

`node_execution_journal` 绑定 task ID、节点、输入摘要、节点版本、attempt、
状态、输出 Artifact ID 和时间。相同输入的 COMPLETED 节点恢复时复用原 State
和 Artifact；输入变化不会错误复用。

恢复边界：

- Research/Quant/Risk 后崩溃：复用已完成 Artifact。
- Approval 后、Proof 前：从 GENERATE_PROOF 继续。
- Proof 后崩溃：复用私有 Proof material 引用和 receipt digest。
- Intent 提交后崩溃：复用既有 task/order 幂等记录。
- Settlement/Execution：继续依赖阶段三唯一约束、Outbox 和 Worker claim。
- 终态 resume：不产生 Proof、Intent、Settlement、Job 或 Receipt。

这不是对任意外部 LLM 的严格 Exactly Once 声明；实现通过输入摘要、Journal、
Artifact 复用和下游幂等键减少重复副作用，并保留明确的不确定外部调用边界。

## 持久预算和错误分类

`agent_tasks` 持久化 max/used steps、tool calls、tokens、replans、deadline 和
乐观 version。预算使用带条件的原子 SQL UPDATE 预留；SQLite 并发测试验证
不会明显超扣。checkpoint 恢复继续使用原计数。Research 重试和冲突修正均消耗
step/replan/tool 预算。

错误在 `agent_runtime/errors.py` 分为：

- 可重试：临时 LLM/Retriever、Tool timeout、临时 DB lock、可恢复 Schema。
- 不可重试：权限拒绝、Artifact 篡改、过期、Risk/Human 拒绝、Approval digest
  不匹配、非法转换、预算耗尽和 Prompt Injection 权限提升。

测试不使用真实 sleep。Event 和 State 只保存 error code、retryable 和截断摘要，
不保存敏感原文。

## 事件时间线

`agent_events` 为每个 task 提供单调 sequence 和 dedupe key，支持 task/trace
查询。事件包括任务、节点、Artifact、Tool 权限、replan、冲突、Risk、Approval、
checkpoint、resume、Proof、Intent、Settlement、ExecutionJob 和终态。

实际“暂停审批—重启—批准—继续”示例：

```text
TASK_CREATED
CHECKPOINT_SAVED(START)
NODE_STARTED/COMPLETED(FETCH_MARKET)
NODE_STARTED/COMPLETED(RUN_RESEARCH)
NODE_STARTED/COMPLETED(RUN_QUANT)
NODE_STARTED/COMPLETED(RUN_RISK)
RISK_APPROVED
NODE_STARTED/COMPLETED(APPLY_RISK_REVISION)
CHECKPOINT_SAVED(BEFORE_WAITING_APPROVAL)
APPROVAL_REQUESTED
CHECKPOINT_SAVED(REQUEST_APPROVAL)
-- process restart --
TASK_RESUMED
APPROVAL_GRANTED
CHECKPOINT_SAVED(APPROVAL_RESOLVED)
PROOF_CREATED
INTENT_SUBMITTED
SETTLEMENT_CREATED
EXECUTION_JOB_CREATED
TASK_COMPLETED
```

事件不含 API Key、私钥、Witness 明文、Proof 正文、完整 Prompt 或
Chain-of-Thought。关键业务事件使用 dedupe key，重复恢复不会重复记录。

## 修改文件

- `.env.example`：Operator 认证边界配置。
- `run_agents.py`：标明动态持久运行时为推荐入口，旧 CLI 保持兼容。
- `src/agent_protocol/artifacts.py`：增加严格 ProposedIntentPayload。
- `src/agent_protocol/roles.py`：Supervisor 声明 ProposedIntent 输出能力。
- `src/layer2_cow/app.py`：注册 Agent Task/HITL API Router。
- `src/agent_runtime/__init__.py`：运行时公开入口。
- `src/agent_runtime/state.py`：CipherMeshState、状态机和动作枚举。
- `src/agent_runtime/planner.py`：Offline/LLM Planner 及白名单验证。
- `src/agent_runtime/models.py`：Approval、Event 和 OperatorAuthorizer。
- `src/agent_runtime/store.py`：任务、预算、审批、事件、checkpoint、Journal、
  Capsule 和 Proof material 持久化。
- `src/agent_runtime/errors.py`：稳定错误分类。
- `src/agent_runtime/runtime.py`：动态 Graph、暂停、恢复和三层闭环。
- `src/agent_runtime/api.py`：任务/事件/审批/取消/resume API。
- `tests/test_agent_runtime.py`：42 项阶段五测试。
- `TEST_REPORT.md`：本报告。

阶段五调试期间创建的五个临时 SQLite 探针文件已经删除，未纳入 Git。

## 实际测试结果

```text
pytest --collect-only -q -p no:cacheprovider
282 tests collected in 3.32s
```

```text
pytest -q tests/test_agent_runtime.py -p no:cacheprovider
42 passed, 1 warning in 41.06s
```

```text
pytest -q -m "not ezkl" -p no:cacheprovider
281 passed, 1 deselected, 1 warning in 55.73s
```

```text
python -m compileall -q src tests run_agents.py
exit code 0

git diff --check
exit code 0
```

唯一普通 warning 是已安装 `websockets.legacy` 的弃用提示。

真实 EZKL：

```text
pytest -q -m "ezkl" -p no:cacheprovider
1 failed, 281 deselected, 4 warnings in 5.31s
```

失败仍位于 `test_real_ezkl_setup_prove_verify` 的 setup：tensor decomposition
整数超出 `base 16384, n 2`，随后 Halo2 general synthesis error，并触发 PyO3
Rust panic。应用层正确转换为 `EZKL_PANIC` 并标记进程不可复用。本阶段未修复
EZKL、未引入 subprocess。

## 未完成能力与风险

- 没有开放式 ReAct、自由工具生成、长期 Memory 或万能 Critic。
- 没有 Agent 质量评估、离线/回放/LLM 三组基线对照；这是下一阶段范围。
- LLM Planner 只有严格适配边界，本阶段不强制真实在线 LLM 互操作。
- SQLite 条件 UPDATE 适合当前单机基线，不适合分布式高吞吐生产。
- 自定义 LangGraph saver 实现当前运行时所需的异步 checkpoint/list 边界，
  不提供完整 time-travel 管理功能。
- 数据表仍使用 `create_all`；生产需要正式迁移。
- OperatorAuthorizer 是接口和 fail-closed 边界，不是完整 OAuth/RBAC。
- Task/Event/Approval API 上线前仍需网关认证和细粒度访问控制。
- Proof material 私有表不得暴露为审计 API。
- 真实 EZKL 量化/PyO3 panic 未解决。
- 真实资金、真实 Router、RPC 和前端均未启用。

## 下一阶段条件

阶段五验收条件已满足，可以进入“Agent 评估与三组基线对照”阶段：

- Graph 能根据结构化状态选择多条真实条件路径。
- Planner 只能选择白名单动作。
- 有界 Research 重试和冲突修正循环已验证。
- BUY/SELL 在任何交易副作用前持久等待人工审批。
- Approval 精确绑定计划和 Artifact 摘要。
- 重启后可从 checkpoint 恢复，重复 resume 不重复关键副作用。
- step/tool/token/replan/deadline 均有持久约束。
- Artifact、checkpoint、Event、AgentRun 和交易生命周期职责清晰。
- 离线无 API Key Demo 可运行。
- 原 239 项非 EZKL 测试无回归。

阶段五在此停止，不自动进入评估阶段，也不自动提交阶段五修改。

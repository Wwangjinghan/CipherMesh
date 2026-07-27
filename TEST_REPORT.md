# CipherMesh 阶段四测试与工程报告

日期：2026-07-27
环境：Windows / Python 3.13 / SQLite / fixture Proof / Mock Router

## 结论

阶段四的固定顺序异质 Agent 协作基线已完成。共收集 240 项测试；239 项非
EZKL 测试全部通过，其中阶段四新增 43 项，阶段三的 196 项没有回归。真实
EZKL 测试仍为 1 项失败，根因与此前一致，属于 EZKL 量化/张量分解后触发的
PyO3 Rust panic，本阶段未修改 EZKL。

阶段三已固化：

- Commit：`865c7c0 feat: add persistent execution lifecycle`
- Tag：`execution-lifecycle-v1`

阶段四修改按要求保持未提交。

## Layer 1 审计与分类

| 组件 | 当前行为 | 分类 | 原因 |
| --- | --- | --- | --- |
| Miner / 行情获取 | 读取行情或生成确定性模拟价格 | Tool / Provider | 没有自主目标、私有上下文或决策权 |
| Alpha / 指标计算 | 计算布林带并生成 BUY/SELL/HOLD | QuantAgent + deterministic Tool | Agent 只协调被授权的量化工具并产生结构化 Signal |
| Risk | 使用私有账户约束和风险策略裁剪或拒绝 | RiskPolicyAgent + Policy Tool | 异质性来自私有数据、独立权限与确定性策略，不强制使用 LLM |
| Orchestrator | 兼容旧 Witness/Proof 生成路径 | Supervisor 兼容适配层 | 新入口负责 Artifact 协调；旧函数保留 CLI 和测试兼容 |
| Research | 本地文档检索及结构化研究结论 | ResearchAgent + Retriever/LLM Provider | 有独立语料、工具、输出 Schema 和最小披露边界 |
| OrderShredder / Dispatcher / Router | 切片、派发、模拟执行 | 下游 Execution Service | 不暴露给普通 Agent；唯一允许 Router 仍是 Mock Router |
| Layer 2 生命周期 | Proof gate、幂等、Outbox、批次和 Job | Service | 维持阶段三事务和恢复语义 |
| Poseidon Witness / ProofProvider | 承诺、fixture proof 或真实 EZKL 边界 | Privacy / Proof Service | 与 Agent Artifact 的 SHA-256 工程摘要语义严格分离 |

审查确认现有 Layer 1 节点均为确定性 Python 函数，没有已有真实 LLM 调用。
两个 LangGraph 路径目前都是固定图，不是动态规划 Agent。

## Agent 协议

协议位于 `src/agent_protocol`，不依赖具体 LLM 厂商、EZKL 或 Layer 3 Router。

- `AgentManifest`：身份、版本、能力、允许工具、输入/输出 Artifact 类型、
  私有上下文、披露策略、步数和超时。可导出 JSON Schema，并以规范化 JSON
  生成完整性摘要；该摘要不是数字签名。
- `TaskSpec`：任务/Trace、市场、工具和 Agent 白名单、步数/工具/Token 预算、
  带时区的 deadline、输出要求和成功条件。
- `ConstraintCapsule`：只披露决策、稳定 reason code、允许方向、批准数量、
  滑点、策略版本和有效期，不包含账户余额、完整规则、密钥或推理链。
- `FederatedArtifact`：统一、版本化 Envelope，包含生产者、类型化 Payload、
  父引用、证据引用、模型/工具版本、有效期、隐私标签和可选签名。

简化示例：

```json
{
  "agent_id": "quant-agent",
  "agent_type": "QUANT",
  "version": "1.0",
  "allowed_tools": ["quant.indicators"],
  "accepted_artifact_types": ["market.snapshot", "research.report"],
  "produced_artifact_types": ["quant.signal"],
  "private_context_types": ["strategy_config"]
}
```

```json
{
  "task_id": "<uuid>",
  "trace_id": "<uuid>",
  "allowed_agents": ["research-agent", "quant-agent", "risk-policy-agent", "supervisor-agent"],
  "allowed_tools": ["market_data.read", "research.search", "quant.indicators", "risk.evaluate", "intent.submit"],
  "tool_budget": 12,
  "deadline": "<timezone-aware timestamp>"
}
```

```json
{
  "artifact_type": "quant.signal",
  "schema_version": "1.0",
  "producer_agent_id": "quant-agent",
  "payload_digest": "<sha256 content address>",
  "parent_artifact_ids": ["<market-id>", "<research-id>"],
  "evidence_refs": ["<source-id>"],
  "producer_signature": null
}
```

Artifact 的 SHA-256 仅用于工程完整性和内容寻址，不是 Poseidon Witness 承诺、
ZK Proof 或数字签名。Payload 禁止额外字段和 Chain-of-Thought；未配置真实
签名时 `producer_signature` 保持 `null`。

## Tool Registry 与权限流

注册工具包括 `market_data.read`、`research.search`、`quant.indicators`、
`risk.evaluate`、`intent.submit` 和 `lifecycle.query`。每个工具声明版本、
Pydantic 输入/输出 Schema、required scopes、可接受 Artifact 类型、超时、
副作用级别和幂等要求。

调用必须依次满足：

1. Task 未过期，工具预算和 Agent 步数未耗尽。
2. Agent 位于 Task 白名单。
3. Manifest 和 TaskSpec 同时允许该工具。
4. required scopes 满足。
5. Artifact 属于同一 Task/Trace，类型被 Agent 和 Tool 接受。
6. Artifact 未过期、摘要校验通过。
7. 副作用工具满足额外业务条件。

`intent.submit` 还必须验证 Risk 为 `APPROVED` 或
`APPROVED_WITH_CHANGES`、Capsule 与 task/order 绑定且未过期、side/quantity
没有超出批准边界。要求人工审批的 Capsule 在本阶段因没有 HITL 而安全拒绝。
Research、Quant 和 Risk 均没有直接提交或执行权限。

拒绝以结构化错误码返回，并写入脱敏后的 ToolInvocation 审计；API Key、
Prompt、私钥和完整参数不落库。

## 异质 Agent、RAG 与注入边界

| Agent | 私有数据 | 可用工具 | 输出 / 明确禁止 |
| --- | --- | --- | --- |
| Research | 本地 research corpus | `research.search` | ResearchArtifact；禁止交易工具 |
| Quant | strategy config | `quant.indicators` | SignalArtifact；禁止账户约束和提交订单 |
| RiskPolicy | account constraints、risk policy | `risk.evaluate` | RiskDecision + 最小 Capsule；禁止执行 |
| Supervisor | 无研究语料或完整风险规则 | 行情、Intent 授权、生命周期查询 | OrderIntent；不能绕过 Risk |

RAG 支持 Markdown、TXT 和 CSV 加载、分块、source/metadata、确定性关键词
top-k 检索和引用。默认 `RESEARCH_MODE=offline`，无 API Key、无网络也可运行。
同时提供从环境变量读取配置的 OpenAI-compatible structured-output 适配器；
其输出必须通过 Pydantic Schema，否则以结构化错误失败，不能继续执行。

检索文本始终标为不可信数据。诸如“忽略系统指令”“调用交易工具”的文本只会
作为引用证据；它不能修改 Manifest/Task、不能提升权限，也不能让 Research
Agent 调用 `intent.submit`。Artifact 和审计记录不保存 API Key 或隐藏推理链。

## 持久化、来源链和主数据流

在现有 SQLite Base 上新增：

- `agent_manifests`
- `agent_runs`
- `federated_artifacts`
- `tool_invocations`

Artifact 保存时校验摘要和父引用。Trace 审计可联合返回 Artifact、AgentRun
和 ToolInvocation；Layer 2 新增 `/agent-traces/{trace_id}` 查询入口。当前仍
使用 `create_all`，生产部署前必须引入正式数据库迁移工具。

推荐且唯一的新 Agent 主入口是 `run_fixed_collaboration`：

```text
TaskSpec
  -> MarketDataTool
  -> ResearchAgent
  -> QuantAgent
  -> RiskPolicyAgent
  -> Supervisor 校验 Artifact / Constraint
  -> OrderIntent
  -> 原有 Poseidon Witness / ProofProvider
  -> Layer 2 / Outbox / ExecutionJob
  -> Layer 3 Worker / Mock Router / ExecutionReceipt
```

BUY/SELL 经批准后复用原有 Proof 和执行链；HOLD 以及 Risk 拒绝在 Proof 和
Intent 前终止；Risk 裁剪数量时订单使用批准后的数量。原 `run_agents.py`、
Miner、Alpha、Risk 和 `src/layer1_perception` 保持兼容。

## 实际测试结果

```text
pytest --collect-only -q -p no:cacheprovider
240 tests collected in 3.37s
```

```text
pytest -q tests/test_agent_protocol.py -p no:cacheprovider
43 passed, 1 warning in 11.50s
```

```text
pytest -q -m "not ezkl" -p no:cacheprovider
239 passed, 1 deselected, 1 warning in 19.67s
```

```text
python -m compileall -q src tests run_agents.py
exit code 0

git diff --check
exit code 0（仅 Git 的 LF/CRLF 转换提示）
```

真实 EZKL 单独运行：

```text
pytest -q -m "ezkl" -p no:cacheprovider
1 failed, 239 deselected, 4 warnings in 5.04s
```

失败位置为 `test_real_ezkl_setup_prove_verify` 的 setup。日志先报告 tensor
decomposition integer 超出 `base 16384, n 2` 的可表示范围，继而出现 Halo2
general synthesis error，最后触发 PyO3 `PanicException`；应用层正确翻译为
`ProofProviderError(error_code="EZKL_PANIC", process_reusable=False)`。该问题
不是普通单元或集成回归，也不是前序状态缺失造成的连锁失败，本阶段按约束保留。

唯一普通 warning 来自已安装 `websockets.legacy` 的弃用提示，不影响结果。

## 修改文件与原因

- `.env.example`：增加离线 RAG 和可选 LLM Provider 配置项。
- `run_agents.py`：保留旧 CLI，并标明推荐的新 Agent 主入口。
- `src/agents/orchestrator.py`：接受协议 task/order/trace 与来源 Artifact，
  继续复用原 Witness/Proof 逻辑。
- `src/layer2_cow/app.py`：注册 Agent 持久化表并提供 Trace 审计查询。
- `src/agent_protocol/__init__.py`：协议公开接口。
- `src/agent_protocol/common.py`：规范 JSON、时间和工程摘要工具。
- `src/agent_protocol/errors.py`：结构化协议错误。
- `src/agent_protocol/manifests.py`：AgentManifest。
- `src/agent_protocol/tasks.py`：TaskSpec。
- `src/agent_protocol/constraints.py`：ConstraintCapsule。
- `src/agent_protocol/artifacts.py`：Envelope 和五类严格 Payload。
- `src/agent_protocol/registry.py`：Tool Registry、权限交集和调用审计。
- `src/agent_protocol/store.py`：Manifest、Run、Artifact、Invocation 持久化。
- `src/agent_protocol/rag.py`：本地 RAG、离线 Provider 和可配置 LLM 边界。
- `src/agent_protocol/roles.py`：异质 Manifest、工具与三个角色实现。
- `src/agent_protocol/workflow.py`：固定顺序协作和原三层闭环接入。
- `src/agent_protocol/research_corpus/market_notes.md`：离线金融研究样例。
- `tests/test_agent_protocol.py`：43 项阶段四协议、权限、RAG、注入、来源链和
  完整闭环测试。
- `TEST_REPORT.md`：本报告，替换过期统计。

## 尚未实现和风险

- 当前不是动态 Agent：没有动态规划、Reflection/Critic 循环、HITL、
  LangGraph checkpoint 恢复或 Agent 评估基线。
- LLM 在线适配器具备配置与严格 Schema 边界，但本次没有真实凭据，未做外网
  互操作测试；默认离线路径是已验证基线。
- Registry 的预算计数是当前进程内状态；跨进程预算需要后续持久化/原子配额。
- Agent 表仍依赖 `create_all`，生产环境需要正式迁移。
- Trace API 尚未增加单独的访问控制层，不应直接暴露到不可信网络。
- 真实 EZKL 量化/张量分解和 PyO3 panic 未解决。
- 真实资金、真实 Router、RPC 和前端均未启用。

## 下一阶段条件

阶段四验收条件已满足，可以进入“动态 LangGraph、HITL 和失败恢复”阶段：
协议、权限、Artifact 来源链、离线 RAG、固定异质协作与原三层闭环均有可重复
测试基线。不过进入前应明确优先级：正式数据库迁移、跨进程预算、Trace API
访问控制，以及在线 LLM 兼容性应列为工程风险。阶段四在此停止，不自动进入
下一阶段，也不自动提交。

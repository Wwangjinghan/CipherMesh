# CipherMesh

**清算工作台**　[下载离线包](https://raw.githubusercontent.com/Wwangjinghan/CipherMesh/product/investor-preview/studio/showcase/CipherMesh-Studio.zip) · [32 秒风控推演](studio/showcase/CipherMesh-challenge.mp4) · [回滚实录](studio/showcase/CipherMesh-demo.mp4) · [本地构建](studio/README.md) · [评审记录](studio/REVIEW.zh-CN.md)

**结算实验**　打开离线包里的 `CipherMesh.html`，选择「结算实验」。指定第 1 至第 10 笔中的任一笔，运行新批次。检查该笔转账时可用授权不足一个最小单位会发生什么。可下载现场生成的完整回执，在另一份工作台中独立复验。

![六方结算实验](studio/showcase/experiment.png)

六个交易台已撮合 24 tBTC，签名前其中一方调低了成交额上限。工作台可试算多达 100 种委托量，供各方比较收付金额的变化，再决定是否采纳方案。独立核验器可检查[单方凭证](studio/showcase/CipherMesh-case.desk.json)，工作台可复验[推演完整回执](studio/showcase/CipherMesh-case.json)。另一个批次演示最后一笔转账的授权额度差一聪时，前九笔转账如何全部回滚，配有[回滚完整回执](studio/showcase/CipherMesh-receipt.json)。

解压离线包后打开 `brief.html`。如需从源码构建，在 `studio` 目录用 Node 24 运行 `npm ci` 和 `npm run build`，打开 `dist/CipherMesh.html` 或 `dist/CipherMesh-Verify.html`。演示使用本地 EVM、临时密钥、测试资产与独立的 Groth16 限额证明电路。下文介绍完整项目。

![风控推演](studio/showcase/scenario.png)

> CipherMesh 是一套面向高约束金融任务的可验证、隐私感知多 Agent 协作与模拟执行系统。

项目展示 Research、Quant、Risk 异质 Agent 如何通过结构化 Artifact、最小 Tool 权限、受限 Supervisor、持久化 HITL、隔离 ZK Worker、撮合和幂等执行组成可审计闭环。

它不是交易产品：不接真实资金，不使用真实 Router，不承诺盈利，也不宣称当前 ZK 电路隐藏了公开输入。

## 推荐入口

唯一推荐的 Agent Runtime 是 `DynamicAgentRuntime`，通过统一 CLI 使用：

```powershell
python -m pip install -r requirements.txt -c constraints-app.txt
python -m src.cli --profile demo-offline doctor
python -m src.cli --profile demo-offline agent-demo --scenario approval
python -m src.cli --profile demo-offline api
```

另开终端启动前端：

```powershell
cd frontend
npm ci
npm run dev
```

访问 `http://localhost:5173`。默认不需要 API Key，使用 Offline Research、Fixture Proof、Mock Router 和模拟资金。后端不可用时，前端会明确显示 `Disconnected`，不会显示伪造成功状态。

## 四个可复现演示

```powershell
# 审批闭环
python -m src.cli --profile demo-offline agent-demo --scenario approval --seed 17

# 冲突检测与有界重规划
python -m src.cli --profile demo-offline agent-demo --scenario conflict --seed 29

# 恶意文档无法提升 Research 权限
python -m src.cli --profile demo-offline agent-demo --scenario prompt-injection --seed 43

# 崩溃恢复和重复 resume 幂等
python -m src.cli --profile demo-offline agent-demo --scenario recovery --seed 59
```

每次演示使用 `.runtime/demos/` 下的新数据库，并输出 task ID、trace ID、UI 路径、关键观察结果和仅针对该运行的清理命令。

## 可选真实 EZKL

```powershell
python -m pip install -r requirements-ezkl.txt
python -m src.cli --profile demo-real-zk zk-demo
```

真实 EZKL 不会自动降级成 Fixture。当前电路输入和输出是公开的；Poseidon v2 Witness commitment 是应用层绑定，不是当前 Bollinger 电路内的 Poseidon 约束。EZKL 证明该电路被执行，不证明 LLM 或 Agent 决策正确，也不证明盈利或市场安全。

## 容器化 Offline Demo

```powershell
docker compose -f compose.demo.yml up --build
docker compose -f compose.demo.yml down
```

Compose 仅绑定 localhost，使用非 root 运行时，不包含 EZKL、PyTorch、证明密钥或真实 Router。真实 EZKL 当前只声明本机隔离 Worker 路径，不声明容器支持。

## 数据库迁移

```powershell
alembic -x database_url=sqlite+aiosqlite:///./new.db upgrade head
alembic -x database_url=sqlite+aiosqlite:///./new.db current
```

开发和测试可以受控使用 `create_all`；`production-guarded` 启动不会创建表，数据库必须位于 Alembic head。已有 `ledger.db` 必须先备份和检查，项目不会自动覆盖或迁移它。

## 评估

数据集包含 48 个经过审查的案例：36 个 development、12 个 heldout，覆盖正常流程、冲突、风险/审批、攻击、恢复及预算/隐私场景。Fixed Workflow、Single Agent 和 Dynamic Multi-Agent 使用相同工具、fixture、预算、风险门和 HITL。

```powershell
python -m src.cli --profile demo-offline benchmark-smoke
python -m src.evaluation.cli check --input .runtime/evaluation-smoke --thresholds benchmarks/ciphermesh_v1/ci_thresholds.json
```

机器结果表明 Multi-Agent 在有界冲突和故障恢复案例中收益更明显，同时增加步骤与本地延迟；简单确定性任务更适合 Fixed Workflow。完整数据见 [EVALUATION_REPORT.md](EVALUATION_REPORT.md)。估算 Token 不会冒充 Provider 账单。

## 测试

```powershell
pytest --collect-only -q -p no:cacheprovider
pytest -q -m "not ezkl" -p no:cacheprovider
pytest -q -m "ezkl" -p no:cacheprovider
python -m compileall -q src tests run_agents.py

cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

## 安全与限制

- 仅使用模拟资金和 Mock Router。
- Fixture Proof 是确定性测试证据，不是真实 ZK。
- 不支持真实钱包、Token 或真实 Router。
- Operator Token 是受限认证边界，不是完整 OAuth/RBAC。
- SQLite 只适合当前单机 MVP，不适合分布式 Worker。
- Online LLM 尚未完成全面互操作验收。
- Artifact hash 提供完整性，不代表发布者签名。
- 不持久化 Chain-of-Thought；API 和前端不展示 Witness 明文、proof body 或私有风险规则。

详细说明见 [英文 README](README.md)、[安全边界](docs/SECURITY.md)、[已知限制](docs/LIMITATIONS.md)、[ZK 威胁模型](ZK_THREAT_MODEL.md)和[面试讲解指南](docs/INTERVIEW_GUIDE.md)。

## 许可证

本项目采用 [Apache License 2.0](LICENSE)，版权声明见 [NOTICE](NOTICE)。

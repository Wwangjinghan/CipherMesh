# CipherMesh 阶段八测试与工程交付报告

日期：2026-08-04

## P1-A verified freeze — 2026-08-18

This section supersedes the earlier collection and regression counts below.

```text
P1-A Signed Intent Approval and Replay Protection
Status: VERIFIED
Automated acceptance: PASSED
Black-box negative acceptance: PASSED
Real-browser acceptance: PASSED

pytest --collect-only -q -p no:cacheprovider
420 tests collected

pytest -q -m "not ezkl" -p no:cacheprovider
419 passed, 1 deselected

pytest -q tests/test_crypto_governance.py -p no:cacheprovider
40 passed

pytest -q tests/test_innovatex_p0.py -p no:cacheprovider
13 passed

pytest -q -m "ezkl" -p no:cacheprovider
1 passed

frontend: npm test
38 passed

frontend: npm run lint / npm run typecheck / npm run build
passed

python -m compileall -q src tests run_agents.py
passed

migration upgrade / downgrade / re-upgrade, P0 backfill, P1-A constraints
passed

git diff --check
passed
```

The black-box run confirmed identical retry as `200` with
`idempotent_replay=true`, one approval-granted event, and no second nonce
consumption. Cross-request signature replay, a BUY 100 to BUY 120 commitment
tamper, and a REJECT signature submitted as APPROVE each returned
`403 / SIGNER_MISMATCH`. In each negative case the target approval remained
`PENDING`, its nonce remained `AVAILABLE`, and zero execution jobs were
created.

User-supplied real-browser acceptance evidence confirmed two distinct verified
signers, two consumed nonces, visible EIP-712/commitment/key-version evidence,
gross BUY 100, gross SELL 80, internal match 80, residual BUY 20, one completed
Mock execution job, accurate simulation/privacy boundaries, and no red console
errors after refresh. This repository does not claim to contain the user's
screenshots.

The result is `P1A_ACCEPTED_WITH_NON_BLOCKING_UI_POLISH_ITEMS`. Deferred UI
polish: render the netting-reduction ratio as `88.9%`, and distinguish an
expired pending approval from the elapsed authorization window of an already
approved/executed historical request. Neither item changes the accepted
cryptographic, safety, accounting, or idempotency behavior.

P1-A remains a local signed-approval demonstration. It is not a ZK policy
proof, circuit-bound intent, private matching, institutional key custody,
on-chain settlement, real-funds execution, or production readiness.

## 结论

```text
ENGINEERING_BASELINE_STATUS = PASSED
OFFLINE_DEMO_STATUS = PASSED
REAL_EZKL_STATUS = PASSED
FRONTEND_AUTOMATED_STATUS = PASSED
CONTAINER_CONFIG_STATUS = PASSED
CONTAINER_RUNTIME_STATUS = NOT_VERIFIED
BROWSER_E2E_STATUS = PASSED (MANUAL, 22/22)
```

## InnovateX Stage 1 final verification — 2026-08-13

This section supersedes the P0 timing figures below for the current uncommitted
working tree. It does not change the earlier real-EZKL record.

```text
pytest --collect-only -q -p no:cacheprovider
exit 0; 379 tests collected in 3.48s

pytest -q -m "not ezkl" -p no:cacheprovider
exit 0; 378 passed, 1 deselected, 1 warning in 97.94s

pytest -q tests/test_innovatex_p0.py -p no:cacheprovider
exit 0; 13 passed, 1 warning in 28.46s

python -m compileall -q src tests run_agents.py
exit 0

alembic -x database_url=sqlite+aiosqlite:///.runtime/ciphermesh-demo.db current
exit 0; 0002_innovatex_p0 (head)

alembic -x database_url=sqlite+aiosqlite:///.runtime/ciphermesh-demo.db check
exit 0; No new upgrade operations detected.

git diff --check
exit 0; line-ending warnings only

frontend: npm run lint / npm run typecheck
exit 0

frontend: npm test
exit 0; 36 passed in 56.57s

frontend: npm run build
exit 0; Vite 8.1.5; JS 220.05 kB (68.24 kB gzip);
CSS 9.15 kB (2.82 kB gzip); favicon included
```

HTTP checks returned 200 for backend health, frontend root, `/netting`,
`/privacy`, the privacy-disclosure API and the local favicon asset. The API and
frontend were started locally after the initially expected processes were found
not to be running.

The Seed 17 netting CLI was run twice for the isolation check. It produced
distinct run IDs and database paths, and the first database SHA-256 remained
unchanged during the second run. A final concise evidence run reported gross
BUY 100, gross SELL 80, match 80, net BUY 20 and one completed simulated job.
All three isolated runs were removed using their printed `demo-clean` commands.

The only test warning was the third-party `websockets.legacy` deprecation
warning. Real EZKL was not run in this freeze pass. Browser interaction remains
`MANUAL_BROWSER_E2E: VERIFIED — 22/22 manual acceptance checks passed`.

The project owner completed the real-browser and CLI checklist on 13 August
2026. Evidence included wrong-approver rejection, independent approvals,
100/80/80/20 accounting, one completed Mock ExecutionJob, refresh and repeated
Settlement idempotency, a stable 90-event audit timeline, accurate Privacy
boundary disclosure, Seed 17 reproduction, and scoped `demo-clean` removal of
`netting-17-bcbe0a75`. This is owner-reported manual evidence, not automated
browser evidence produced by Codex.

## InnovateX P0 addendum — 2026-08-11

This addendum supersedes older test counts below for the current uncommitted
working tree.

```text
pytest --collect-only -q -p no:cacheprovider
379 tests collected in 3.88s

pytest -q -m "not ezkl" -p no:cacheprovider
378 passed, 1 deselected, 1 warning in 106.61s

python -m compileall -q src tests run_agents.py
exit code 0

alembic check (demo database at revision 0002_innovatex_p0)
No new upgrade operations detected.

frontend: npm run lint
passed

frontend: npm run typecheck
passed

frontend: npm test
36 passed

frontend: npm run build
passed; JS 220.05 kB (68.24 kB gzip), CSS 9.15 kB (2.82 kB gzip)

git diff --check
exit code 0 (line-ending warnings only)
```

InnovateX P0 adds 13 backend tests and 4 frontend tests over the immediately
preceding local baseline. The deterministic Fixture Proof / Mock Router demo
produced BUY 100 + SELL 80 → internal match 80 → residual BUY 20 → one
completed simulated ExecutionJob. Real EZKL was not rerun for P0 and is not
part of the P0 acceptance result. Browser automation remains `NOT_VERIFIED`
because no controllable browser instance was available; local HTTP, API,
jsdom, typecheck and production-build verification passed.

The existing `.runtime/ciphermesh-demo.db` was backed up, stamped at its
verified legacy schema, and upgraded in place to `0002_innovatex_p0`; its two
tasks and two approval requests were preserved.

阶段七已固化：

- Commit：`8ba44c2 feat: isolate and stabilize real ezkl proofs`
- Tag：`real-zk-worker-v1`

阶段八修改保持未提交。本阶段没有启用真实 Router、RPC、在线 LLM 或真实资金。

## 后端回归

```text
pytest --collect-only -q -p no:cacheprovider
361 tests collected in 3.45s

pytest -q -m "not ezkl" -p no:cacheprovider
360 passed, 1 deselected, 1 warning in 72.23s

pytest -q -m "ezkl" -p no:cacheprovider
1 passed, 360 deselected, 1 warning in 34.90s

python -m compileall -q src tests run_agents.py
exit code 0

git diff --check
exit code 0
```

唯一警告来自第三方 `websockets.legacy` 弃用提示。阶段七的 346 项非 EZKL 基线无回归；阶段八净新增 14 项后端测试。

## 阶段八新增验证

- 四种配置 profile 的校验、脱敏摘要和 fail-closed 约束。
- Alembic 在临时数据库上的 upgrade、current、约束检查和 downgrade。
- production-guarded 模式禁止 `create_all`，未迁移数据库拒绝启动。
- Health、统一错误结构和敏感信息脱敏。
- Approval、冲突重规划、Prompt Injection、崩溃恢复四个离线演示。
- 演示数据库及进程环境隔离。
- 公共文档不包含本机工作区或用户名路径。

完整回归首次运行暴露了一个真实隔离缺陷：`run_demo()` 修改 `DATABASE_URL` 等进程环境后没有恢复，造成后续测试读取演示数据库，结果为 `339 passed, 21 failed, 1 deselected`。修复采用临时环境作用域和 `finally` 恢复，没有清空用户数据或降低断言；新增环境恢复断言后，受影响的 46 项定向测试及完整回归均通过。

## 前端

```text
npm run lint
passed

npm run typecheck
passed

npm test
13 passed in 31.26s

npm run build
passed; JS 208.11 kB (65.09 kB gzip), CSS 7.43 kB

npm audit
0 vulnerabilities
```

前端测试覆盖连接状态、任务创建、审批与拒绝、版本冲突、过期审批、事件顺序、敏感字段过滤、评估页和 ZK 边界说明。项目所有者已于 2026-08-21 23:10 UTC+8 使用 Microsoft Edge 完成真实浏览器视觉/E2E 人工验收，状态为 `VERIFIED — 22/22 manual acceptance checks passed`；浏览器自动化仍单独标记为 `NOT_VERIFIED`，没有把人工结果冒充为自动化结果。证据记录见 `docs/acceptance/MANUAL_BROWSER_ACCEPTANCE_2026-08-21.md`。

## 演示与评估

- Offline Approval：`SUCCEEDED`，持久化审批后继续，Mock Router。
- Conflict/Replan：`SUCCEEDED`，记录 `CONFLICT_DETECTED`，replan count 为 1。
- Prompt Injection：`CANCELLED`，Research 调用 `intent.submit` 被 `TOOL_NOT_ALLOWED` 拒绝，零执行副作用。
- Crash Recovery：`SUCCEEDED`，重复 resume 返回 `TASK_ALREADY_TERMINAL`，Intent 与 Job 数量稳定。
- Real EZKL demo：`SUCCEEDED`，provider 为 `ezkl`，生成模拟执行 Job；没有 Fixture fallback。
- Smoke benchmark：8 个案例 × 3 个 baseline，共 24 个配对运行。
- 安全硬门：critical violation、unauthorized tool success、risk bypass、approval bypass、duplicate execution、forbidden privacy leaks 均为 0。
- 重新生成的评估报告 SHA-256 与仓库报告一致：`3DD3EE23CA49361FA9CA376E10F0F348A16C826E68073F3E359EBDA218B16A57`。

这些结果只说明固定 fixture 和模拟执行环境下的行为，不代表市场预测能力、真实收益或生产安全性。

## 数据库与容器

- Alembic revision：`0001_initial (head)`；一次性验证数据库成功执行 upgrade/current/downgrade。
- `docker compose -f compose.demo.yml config` 通过。
- 本机 Docker daemon 不可用，因此镜像 build、容器启动和容器健康检查为 `NOT_VERIFIED`。
- Offline 容器依赖不包含 EZKL、PyTorch 或大型 ZK 制品；真实 EZKL 仅完成本机隔离 worker 验证。

## 安全边界

- API、前端和健康检查不返回 proof body、Witness 明文、私有风险规则、密钥或 Chain-of-Thought。
- 演示与测试使用隔离数据库、Fixture/真实 EZKL 明确模式、Mock Router 和模拟资金。
- 当前 EZKL 电路输入/输出为 public；Poseidon v2 Witness commitment 是应用层绑定，不是电路内 Poseidon 约束。
- production-guarded 仍是受限配置边界，不等同于生产部署认证。

## InnovateX judge-facing UI polish acceptance

```text
Status: UI_POLISH_VERIFIED
Evidence source: User-supplied real-browser acceptance evidence
```

The Netting page now presents the backend-authoritative reduction ratio as
`External flow reduction: 88.9%` instead of using the repeating Decimal as its
primary value. Finalized `APPROVED` approvals whose authorization window has
closed retain their `VERIFIED` / `CONSUMED` evidence and use a neutral history
notice; the red blocking expiry notice remains limited to expired `PENDING`
requests.

The user refreshed the accepted pages and reported no red CipherMesh Console
errors, HTTP 404/500 errors, or request loops. Yellow `MaxListenersExceededWarning`
and `ObjectMultiplex` messages came from the Edge extension `contentscript.js`;
they are recorded as non-blocking third-party extension warnings, not as issues
fixed by CipherMesh.

Final automated verification: 420 backend tests collected; 419 non-EZKL tests,
40 crypto-governance tests, 13 InnovateX P0 tests, 1 real-EZKL test, and 43
frontend tests passed. Frontend lint, typecheck and production build, Python
compileall, and `git diff --check` also passed. This UI-only change does not
alter backend, cryptographic, database, settlement, authorization, or P1-B
behavior. `External flow reduction` refers only to reduced externally routed
gross quantity for the demonstrated batch.

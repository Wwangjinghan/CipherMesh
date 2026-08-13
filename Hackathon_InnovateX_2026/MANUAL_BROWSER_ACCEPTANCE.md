# CipherMesh 人工浏览器验收清单

状态：`VERIFIED — 22/22 manual acceptance checks passed`

验收人：项目所有者（用户报告）

浏览器及版本：真实浏览器人工验收；具体版本未记录

验收日期、时间及时区：2026-08-13，Asia/Singapore

必须在真实浏览器中实际执行对应步骤后，才能把状态从 `NOT_VERIFIED` 改成 `PASS` 或 `FAIL`。记录失败证据时，不得暴露本地用户名、绝对路径、凭据、Cookie 或私人数据。

建议使用以下地址，避免 `127.0.0.1` 与当前 CORS 白名单不一致：

```text
http://localhost:5173/netting
http://localhost:5173/privacy
```

| 序号 | 状态 | 操作 | 预期结果 | 失败时需要保留的证据 | 截图建议 | 是否阻断提交 |
| ---: | --- | --- | --- | --- | --- | --- |
| 1 | PASS | 使用文档中的离线配置启动 API。 | API 在 localhost 启动；健康接口返回 200；页面或日志明确标识 Fixture Proof 和 Mock 执行。 | 脱敏后的终端错误与健康接口状态。 | 可选；裁掉本地路径和用户名。 | 是 |
| 2 | PASS | 使用 `npm run dev` 启动前端。 | Vite 在 localhost 启动，终端没有红色错误。 | 脱敏后的终端错误和浏览器 Console 错误。 | 可选。 | 是 |
| 3 | PASS | 打开 `/netting`。 | 页面正常加载，没有白屏、路由错误或 Console 红色错误。 | URL 路径、页面错误，以及删除私人路径后的 Console 堆栈。 | 截图1候选。 | 是 |
| 4 | PASS | 选择或输入确定性 Seed 17。 | Seed 17 能通过校验，创建 Demo 的按钮保持可用。 | 输入校验文字和网络请求 Payload。 | 通常不需要截图。 | 是 |
| 5 | PASS | 创建双 Agent Demo。 | 页面出现一个批次和两个 Task，状态为 `WAITING_APPROVAL`。 | 脱敏后的 POST 响应和页面状态。 | 截图1候选。 | 是 |
| 6 | PASS | 检查 BUY 100 和 SELL 80 的归属。 | BUY 属于 Agent A Principal，SELL 属于 Agent B Principal，并且两个 Principal ID 不同。 | 页面显示的两个 Principal 字段和脱敏后的响应片段。 | 纳入截图1。 | 是 |
| 7 | PASS | 检查两个 ApprovalRequest。 | 显示两个不同的审批请求 ID，以及两个不同的 Required Approver。 | 脱敏后的 ID 和状态；不得包含任何凭据。 | 审批前后可作为截图2。 | 是 |
| 8 | PASS | 使用安全的本地 API 或客户端，以错误 Approver 尝试审批。 | 后端返回 403 和 `APPROVAL_PRINCIPAL_MISMATCH`；审批仍保持 Pending。 | HTTP 状态码、错误码，以及未改变的页面状态。 | 可选的失败路径截图。 | 是 |
| 9 | PASS | 使用正确 Approver 分别批准两个资源。 | 两个审批各自独立变为 Approved；绑定的资源字段没有改变。 | 网络请求状态和页面上的两个审批卡片。 | 截图2候选。 | 是 |
| 10 | PASS | 执行 Shared Settlement。 | 批次进入 Settled 或 Executed 状态；没有出现重复或无关的 Job。 | Settlement 响应，以及可能出现的 Console 或页面错误。 | 截图3候选。 | 是 |
| 11 | PASS | 检查 Gross BUY。 | 后端计算的 Gross BUY 显示为 `100 BTC`。 | 页面数值和脱敏后的 API 字段。 | 截图3。 | 是 |
| 12 | PASS | 检查 Gross SELL。 | 后端计算的 Gross SELL 显示为 `80 BTC`。 | 页面数值和脱敏后的 API 字段。 | 截图3。 | 是 |
| 13 | PASS | 检查 Internal Match。 | Internal Match 显示为 `80 BTC`。 | 页面数值和脱敏后的 API 字段。 | 截图3。 | 是 |
| 14 | PASS | 检查净敞口。 | Net Exposure 显示为 `BUY 20 BTC`。 | 页面数值和脱敏后的 API 字段。 | 截图3。 | 是 |
| 15 | PASS | 检查 Execution Job。 | 只有一个 BUY 20 的 Mock Router Job，并达到模拟完成状态。 | Job 数量、方向、数量和状态；不要包含本地数据库信息。 | 截图4。 | 是 |
| 16 | PASS | 刷新页面。 | 刷新后仍能看到同一批次、审批、账务结果和 Job，且数据保持一致。 | 刷新前后数值，以及失败的网络请求（如有）。 | 可选。 | 是 |
| 17 | PASS | 再次触发 Settlement。 | 返回幂等结果；仍然只有一个 Job，没有重复 Receipt 或 Event。 | 操作前后的 Job 和 Event 数量。 | 可选的失败路径截图。 | 是 |
| 18 | PASS | 检查 Audit Timeline。 | 审批、Proof/Intent、撮合、净敞口、Job 和完成事件顺序正确，并具有相同关联 ID。 | 缺失或重复的事件名，以及脱敏后的响应。 | 截图4。 | 是 |
| 19 | PASS | 打开 `/privacy`。 | 所有已记录角色和字段的披露矩阵正常渲染，没有 Console 错误。 | 页面错误、Console 错误和 API 状态。 | 截图5。 | 是 |
| 20 | PASS | 检查安全与隐私边界说明。 | UI 明确说明 Fixture Proof、Mock Router、模拟环境/无真实资金、撮合不是私密撮合、当前 EZKL 输入输出公开，以及 Poseidon 未绑定到电路。 | 记录任何缺失或相互矛盾的标签。 | 纳入截图3至截图5。 | 是 |
| 21 | PASS | 仅使用 CLI 输出的 `demo-clean --run-id ...` 命令清理 Demo 数据。 | 只删除指定的隔离运行目录；现有 Demo 数据库仍然保留。 | 命令输出，以及任何超范围删除的证据。 | 不需要截图。 | 是 |
| 22 | PASS | 使用 Seed 17 再完整运行一次。 | 生成新的 ID；再次得到相同的 100/80/80/20 结果，并且没有旧状态污染。 | 第二次运行的 ID、数值、Job 数量和任何污染现象。 | 可选的最终证据截图。 | 是 |

## 验收结论

- 总体状态：`VERIFIED — 22/22 manual acceptance checks passed`
- 阻断问题：无
- 验收人签名或姓名：项目所有者（用户报告）
- 备注：错误审批人返回 `403 / APPROVAL_PRINCIPAL_MISMATCH`；正确审批、100/80/80/20 账务、单一 `COMPLETED` Mock ExecutionJob、刷新与重复 Settlement 幂等、90 条 Audit、Privacy 边界、Seed 17 复现及隔离清理均通过。

清理证据：

```json
{
  "removed": "netting-17-bcbe0a75",
  "scope": ".runtime/demos"
}
```

该证据由项目所有者在真实浏览器与 CLI 中人工执行并报告；Codex 没有将自动化测试冒充为浏览器验收。

只有全部阻断步骤均为 `PASS`，才能把总体状态改成 `PASS`。如果任一步骤失败，请保持 `FAIL`，不要为了推送 GitHub 而跳过或弱化该步骤。

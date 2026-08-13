# CipherMesh 提交截图计划

仅在完成 `MANUAL_BROWSER_ACCEPTANCE.md` 后拍摄正式提交截图。截图应使用 Demo Fixture；尽量裁掉无关浏览器界面；关闭无关标签页；上传前逐张检查敏感信息。

## 截图1：两个独立 Agent 的交易意图

- 应包含：`/netting` 页面、Seed 17、两个不同 Principal、BUY 100 BTC、SELL 80 BTC，以及 Simulation 标识。
- 应隐藏：完整 Approval Digest；会干扰展示的 Task ID；本地用户名和路径；浏览器用户资料；Cookie；DevTools 中的秘密；无关标签页。
- 对应评分项：问题清晰度、赛道相关性、产品与 Demo 清晰度。
- 推荐英文 Caption：**“Two independently governed financial Agents submit offsetting simulated intents under separate ownership boundaries.”**
- 中文含义：两个独立治理的金融 Agent，在各自的所有权边界下提交方向相反的模拟交易意图。
- 是否必须标明 Simulation：**是——使用 Fixture 数据，不涉及真实资金。**

## 截图2：资源绑定审批已经完成

- 应包含：两个不同的 ApprovalRequest、两个不同的 Required Approver、Approved 状态，以及绑定的方向、数量、限价和过期时间。
- 应隐藏：完整 Digest、Authorization Header、Cookie、绝对路径，以及任何非 Fixture 身份信息。
- 对应评分项：技术质量、安全性、Human Governance。
- 推荐英文 Caption：**“Each resource owner approves only its exact, versioned intent; one Agent cannot approve for the other.”**
- 中文含义：每个资源所有者只能批准自己的精确版本化意图，一个 Agent 不能替另一个 Agent 审批。
- 是否必须标明 Simulation：**是——这是 Demo 身份边界，不是完整 RBAC。**

## 截图3：从 Gross Intent 到 Net Exposure

- 应包含：Gross BUY 100、Gross SELL 80、Internal Match 80、Net BUY 20，以及“后端权威账务”说明。
- 应隐藏：无关 Task、数据库路径、终端输出和浏览器私人数据。
- 对应评分项：创新性、真实使用场景、Demo 结果。
- 推荐英文 Caption：**“CipherMesh matches 80 BTC internally and reduces 180 BTC of gross simulated intent to one 20 BTC residual.”**
- 中文含义：CipherMesh 在内部撮合80 BTC，将总计180 BTC的模拟 Gross Intent 减少为一个20 BTC的残余净敞口。
- 是否必须标明 Simulation：**是——这是应用层撮合，不是私密撮合，也不是链上结算。**

## 截图4：Mock ExecutionJob 和审计时间线

- 应包含：唯一一个 BUY 20 Job、Mock Router 标识、模拟完成状态，以及相互关联的 Audit Events。
- 应隐藏：Proof Body、Witness 明文、未受限的源文档、Risk Rule 内容、本地数据库路径和授权值。
- 对应评分项：技术执行、可靠性、可审计性。
- 推荐英文 Caption：**“Only the residual BUY 20 becomes one idempotent Mock Router job, with a correlated audit trail.”**
- 中文含义：只有残余的 BUY 20 会生成一个幂等的 Mock Router Job，并具有完整关联的审计轨迹。
- 是否必须标明 Simulation：**是——使用模拟资金和 Mock Router。**

## 截图5：Privacy Disclosure Matrix

- 应包含：角色与字段矩阵，以及以下明确说明：撮合不是私密撮合；Fixture Proof 不是真实 ZK；当前 EZKL 输入输出公开；Poseidon 尚未绑定到电路。
- 应隐藏：本地路径、环境变量值、私人邮箱、真实的私有规则或文档，以及浏览器用户资料。
- 对应评分项：负责任创新、透明度、隐私和安全边界。
- 推荐英文 Caption：**“CipherMesh documents what each role can see—and what the current prototype does not cryptographically hide.”**
- 中文含义：CipherMesh 明确记录每个角色能看到什么，以及当前原型尚未通过密码学方式隐藏什么。
- 是否必须标明 Simulation：**是——这是 Privacy-aware 原型，不是私密 ZK 撮合。**

## 所有截图的禁止项

不得使用包含以下内容的图片：

- API Key、Token、Cookie、私钥或助记词；
- 本地用户名或绝对路径；
- 数据库路径或数据库内容；
- 私人邮箱或可识别真实账户的信息；
- 无关浏览器标签页；
- Proof Body 或 Witness 明文；
- 未受限的 Risk Rule；
- Student Proof 或其他身份证明。

根目录中的旧设计风格图片不能作为当前 P0 UI 的实现证据；如果确实需要使用，必须单独标注为“历史概念设计”，不得暗示它们是当前可运行页面。

## 拍摄完成后的检查

每张截图拍摄后请确认：

- [ ] 数值与当前 Demo 一致；
- [ ] Simulation/Fixture/Mock 边界清楚可见；
- [ ] 没有敏感信息；
- [ ] 没有与当前实现相矛盾的声明；
- [ ] Caption 与图片内容一致；
- [ ] 图片裁剪后仍能看出 CipherMesh 页面和功能上下文。

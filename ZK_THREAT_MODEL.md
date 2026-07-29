# CipherMesh ZK Threat Model

## 当前证明命题

`ezkl-bb-v1` 证明：给定电路所使用的价格窗口，固定版本的
`BollingerBandModel` 被执行并产生 Proof 中绑定的 signal、upper、middle、lower
和 bandwidth 输出。验证同时绑定固定的 VK、settings、SRS 和 circuit bundle。

它不证明整个 Agent 决策正确，也不证明研究文本、Risk 策略、人工审批或交易执行正确。

## 输入

当前 EZKL settings 将模型 input/output visibility 都设为 public。

- Public：归一化价格窗口及 EZKL 模型输出。
- Worker 临时数据：Witness 文件、PK 使用过程和 Proof 生成中间状态。
- 应用层 Receipt：task/order、nonce、过期时间、Poseidon Witness commitment、
  应用 public input digest、Manifest digest 和 Proof digest。

当前模型没有把原始价格作为私有电路输入，因此不能宣称价格由 ZK 隐藏。

## Poseidon v2 与 Proof

Poseidon v2 Witness commitment 绑定 CipherMesh 的价格承诺、决策承诺和完整性字段。
当前 Bollinger ONNX 电路没有计算或校验该 Poseidon commitment。Provider 把 commitment
写入 Receipt 并在应用层验证上下文中匹配，但这不是电路约束。

因此：

- EZKL Proof 证明指定 Bollinger 电路执行。
- Poseidon commitment 承诺应用 Witness。
- 当前二者由受信任 Provider/Receipt 协议关联，而非由同一个 ZK 电路密码学关联。

在未来宣称端到端电路绑定之前，需要把 Poseidon commitment 或等价可验证关系纳入
电路 public inputs 和约束。

## Artifact hash

ONNX、settings、compiled circuit、SRS、PK、VK、Proof 和 Manifest 使用 SHA-256
做文件完整性摘要。它们用于检测意外或恶意篡改，不是数字签名，不证明生成者身份，
也不能替代 ZK soundness。

## 信任假设

- EZKL 23.0.5、Halo2、PyTorch/ONNX 导出和操作系统进程隔离按预期工作。
- 配置的 Worker Python、Artifact root 和 Manifest 路径由部署方控制。
- 父进程的 Manifest、digest、版本和 Proof verification 检查没有被绕过。
- PK 保持机密和完整；VK/电路版本分发可信。
- Fixture/Mock 永不在 Production 被选择。

## 防止或降低的攻击

- EZKL/PyO3 panic 污染长期 Agent API 进程。
- 未授权 operation、路径逃逸和命令注入。
- Worker timeout、异常退出、缺失/损坏响应被误认为成功。
- 旧 VK、错误 circuit/model 或被篡改制品静默复用。
- setup 失败覆盖既有合法 bundle。
- 并发 setup 覆盖和部分 Proof 被当作有效 Proof。
- Production 在 Worker 失败后自动降级 Fixture/Mock。

## 不防止的攻击或错误

- EZKL、Halo2 或底层密码学实现的未知 soundness 缺陷。
- 被攻陷的宿主机、Worker Python、PK 或 Artifact root。
- ONNX 导出与业务策略的所有边界语义差异。
- 公共价格输入泄露。
- Provider 应用层绑定被攻陷时，Proof 与 Poseidon commitment 的替换。
- 恶意或错误市场数据、研究语料、LLM 输出、Risk 规则或人工审批。
- 真实 Router、链上合约、RPC、资金托管和结算风险。

## 明确不证明

- 不证明 LLM 研究或推理正确。
- 不证明 Agent 整体决策正确。
- 不证明策略盈利或市场预测准确。
- 不证明真实市场执行安全。
- 不证明所有私有数据均未泄露。
- 不证明 CipherMesh 已具备生产部署安全性。

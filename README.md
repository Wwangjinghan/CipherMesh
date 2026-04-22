# CipherMesh
Zero-Knowledge Coincidence of Wants Dark Pool
# 🛡️ ZK-CoW: Zero-Knowledge Dark Pool Trading Network

![License](https://img.shields.io/badge/License-MIT-blue.svg)
![Go](https://img.shields.io/badge/Go-1.21+-00ADD8.svg)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB.svg)
![ZK](https://img.shields.io/badge/ZK-EZKL-purple.svg)
![Status](https://img.shields.io/badge/Status-Active_Development-success.svg)

> 基于零知识证明 (ZK) 与需求巧合 (CoW) 的多智能体隐私暗池交易网络。实现了“数据不出本地、协同无需信任、执行隐蔽无痕”的高频量化交易闭环。

---

## 🏗️ 系统全局架构设计 (Architecture Blueprint)

整个系统分为四大逻辑层，自上而下实现了 **“意图生成 -> 信任校验 -> 内部对冲 -> 隐蔽执行”** 的完美闭环：

### 1. 感知与决策层 (Alpha Generation Layer)
* **技术栈：** Python / LangGraph
* **核心逻辑：** 由多个独立的本地 Agent 节点组成（代表不同策略或机构）。挂载私有 RAG，生成带有 ZK 证明的加密交易意图（如：`{Intent: Buy 100 ETH, Price Limit: 3000, Proof: 0x...}`）。

### 2. 信任控制面 (Trust & Control Plane)
* **技术栈：** EZKL / Solidity
* **核心逻辑：** 验证节点（或 L2 智能合约）验证 Agent 提交的 ZK 证书（ZK-Certificate）。验证通过后，将加密意图放行至暗池。

### 3. 核心撮合层 (CoW Dark Pool Layer) 
* **技术栈：** Go / Rust
* **核心创新：** 接收全网验证过的交易意图，在一个极短的时间窗口（如 `500ms`）内，寻找多方意图的 **需求巧合（Coincidence of Wants）**。
* **示例：** 如果 A 要买 100 ETH，B 要卖 40 ETH，系统直接按内部公允价格结算这 40 ETH，无需上链。输出内部对冲后剩余的 **净敞口（Net Exposure）**，即 60 ETH 的净买单。

### 4. 隐蔽执行层 (Stealth Execution Layer)
* **技术栈：** Go
* **核心逻辑：** 接收净敞口指令进行链上结算。
    * **碎单与噪声引擎（Order Shredder）：** 将 60 ETH 的大单，利用泊松分布拆解为 N 个时间、金额不规律的碎单，并掺杂 1% 的随机反向噪音交易。
    * **多端点路由（Multi-Router）：** 利用一次性隐蔽地址，分别通过 Uniswap、1inch 等多渠道广播。

---

## 🗺️ 项目规划 (Project Roadmap)

本项目采用 **“由内向外，先核心后外围”** 的敏捷开发模式，预计总周期为 3-4 个月。

- [ ] **阶段一：大脑与护盾（Agent 基建与 ZK 验证）** - [ ] 使用 `LangGraph` 搭建本地投研 Agent 工作流（Miner -> Brain -> Risk）。
  - [ ] 用 Python 编写核心风控模型（例如最大回撤限制、白名单资产池）。
  - [ ] 利用 `EZKL` 将该风控模型编译为 ZK 电路，实现本地推理并生成 Proof。
- [ ] **阶段二：心脏（CoW 暗池撮合引擎）** - [ ] 用 Go 构建内存池（Mempool）服务，通过 gRPC/WebSocket 接收加密意图。
  - [ ] 实现 `Batch Auction`（批量拍卖）算法：寻找能实现最大交易量（Max Volume）的统一清算价格。
  - [ ] 完成内部账本的状态更新，剥离出未能对冲的净敞口（Net Exposure）。
- [ ] **阶段三：刺客（碎单噪声引擎与多路由部署）** - [ ] 开发 `Order Shredder` 模块：基于泊松分布生成执行时间戳，基于高斯分布生成单笔交易金额。
  - [ ] 开发 `Noise Generator` 模块：按比例自动生成对抗性假订单。
  - [ ] 开发钱包管理模块，动态调用一次性派生地址。
- [ ] **阶段四：实战与联调（模拟盘与测试网）** - [ ] 启动 3-5 个配置不同策略的本地 Agent。
  - [ ] 注入历史高频数据流，压测 CoW 引擎撮合成功率。
  - [ ] 对接以太坊 Sepolia 测试网，验证碎单引擎的链上“伪装”形态。

---

## ⚙️ 核心模块详细执行步骤

### 🛠️ 模块一：CoW 暗池撮合引擎 (Go)
1.  **数据结构：** 定义 `Intent` 结构体，包含 `AgentID`, `AssetPair`, `Side`, `Amount`, `LimitPrice`, `Timestamp`, 以及 `ZK_Cert_Signature`。
2.  **批处理窗口 (Batch Window)：** 使用 Go 的 `time.Ticker` 设定 `500ms` 撮合周期。所有 `Intent` 暂存入并发安全的内存队列。
3.  **统一清算价格 (Uniform Clearing Price)：** 触发时冻结队列。买单按降序排（需求曲线），卖单按升序排（供给曲线），寻找交点确定结算价格。
4.  **生成净敞口：** 遍历成交列表，扣除内部抵消额度，将剩余 `Amount` 汇总为 `NetExposure` 对象并传递。

### 🛠️ 模块二：碎单交易噪声引擎 (Order Shredder)
1.  **参数接收：** 接收 `NetExposure`（如：1 小时内买入 10 ETH）。
2.  **时间戳生成 (泊松分布)：** 引入 `math/rand`。设定平均执行间隔 $ \lambda $（如 2 分钟）。利用指数分布生成随机时间间隔 $ \Delta t = - \ln(U) / \lambda $（其中 U 为 (0,1) 均匀随机数）。
3.  **订单拆解 (高斯分布)：** 将总额按均值 $\mu = 0.5$ ETH，标准差 $\sigma = 0.2$ 进行随机切割，并限制最小值防止 Gas 亏损。
4.  **噪音注入 (Adversarial Noise)：** 随机插入 5% 的“反向极小单”干扰链上分析。
5.  **异步执行：** 订单序列送入 Go 协程池（Worker Pool），配合定时任务调度器执行。

---

## 📂 仓库结构 (Monorepo)

```text
CipherMesh/
├── agents/             # Python - LangGraph 多智能体工作流与风控模型
├── circuits/           # Python/EZKL - ZK 风控电路编译与证明生成
├── core-engine/        # Go - CoW 暗池撮合引擎与内存池
├── stealth-router/     # Go - 碎单噪声引擎与多端点交易路由
└── docs/               # 架构图与 API 文档

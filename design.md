# CipherMesh — 第一层 & 第二层实现文档

> Layer 1 感知与决策层（Perception & Decision Layer）
> Layer 2 CoW 执行层（Coincidence-of-Wants Execution Layer）
> 技术栈：Python 3.10+ · LangGraph · CCXT · pandas-ta · FastAPI · polars · scipy · httpx · pydantic v2

---

## 目录

**Layer 1**

1. [项目结构](#1-项目结构)
2. [Step 1 — 项目初始化与 AgentState 设计](#2-step-1--项目初始化与-agentstate-设计)
3. [Step 2 — 四节点多 Agent DAG](#3-step-2--四节点多-agent-dag)
4. [Step 3 — Witness 生成器（ZK 公共输入）](#4-step-3--witness-生成器zk-公共输入)
5. [数据流全景（Layer 1）](#5-数据流全景)
6. [安装与运行](#6-安装与运行)

**Layer 2**

7. [Layer 2 项目结构](#7-layer-2-项目结构)
8. [数据模型（models.py）](#8-数据模型modelspy)
9. [撮合引擎（engine.py）](#9-撮合引擎enginepy)
10. [FastAPI 网关（app.py）](#10-fastapi-网关apppy)
11. [账本系统（ledger.py）](#11-账本系统ledgerpy)
12. [Layer 1 → Layer 2 集成（run_agents.py）](#12-layer-1--layer-2-集成run_agentspy)
13. [集成测试（test_full_loop.py）](#13-集成测试test_full_looppy)
14. [Layer 2 数据流全景](#14-layer-2-数据流全景)

---

# ── LAYER 1 ──────────────────────────────────────────────────────────────────

## 1. 项目结构

```
CipherMesh/
├── .env.example                            # API Key 配置模板
├── requirements.txt                        # 依赖清单
├── run_agents.py                           # 命令行入口
│
├── src/
│   ├── layer1_perception/                  # Layer 1 骨架模块
│   │   ├── state.py                        # AgentState（通用感知层状态）
│   │   ├── graph.py                        # LangGraph 骨架
│   │   └── nodes/
│   │       ├── market_data.py              # CCXT 行情抓取
│   │       ├── account.py                  # 账户状态获取
│   │       ├── strategy.py                 # RSI+MACD 策略节点
│   │       └── decision.py                 # 决策/意图生成
│   │
│   ├── agents/                             # 布林带多 Agent 流水线
│   │   ├── state.py                        # PipelineState
│   │   ├── miner.py                        # Miner_Agent
│   │   ├── alpha.py                        # Alpha_Agent
│   │   ├── risk.py                         # Risk_Agent
│   │   ├── orchestrator.py                 # Orchestrator
│   │   └── graph.py                        # DAG 组装
│   │
│   └── privacy/
│       └── witness_generator.py            # ZK 公共输入生成器
│
└── tests/layer1/
    ├── test_state.py                       # AgentState 结构测试
    ├── test_agents.py                      # 各节点单元测试
    ├── test_witness.py                     # Witness 完整性测试
    └── test_buy_flow.py                    # BUY 全流程集成测试
```

---

## 2. Step 1 — 项目初始化与 AgentState 设计

### 目标

定义 LangGraph 节点间传递数据的统一契约，覆盖从行情感知到交易意图的完整信息链路。

### 核心文件：`src/layer1_perception/state.py`

#### 子结构层级

```
OHLCV               → 单根 K 线（timestamp / open / high / low / close / volume）
OrderBookLevel      → 单档挂单（price / size）
MarketData          → 完整行情快照（OHLCV 列表 + 买卖盘 + 技术指标）
Position            → 单个持仓（方向 / 数量 / 入场价 / 未实现盈亏）
OpenOrder           → 挂单记录
AccountState        → 账户全貌（权益 / 可用保证金 / 持仓列表 / 挂单列表）
StrategySignal      → 策略信号（方向 / 强度 0~1 / 原因 / 指标元数据）
TradeIntent         → 交易意图（action / order_type / 数量 / 价格 / SL / TP / 置信度）
```

#### AgentState Reducer 设计

| 字段 | 类型 | Reducer | 说明 |
|---|---|---|---|
| `market_snapshots` | `list[MarketData]` | `operator.add` | 各行情节点追加，不覆盖 |
| `signals` | `list[StrategySignal]` | `operator.add` | 策略节点追加 |
| `trade_intents` | `list[TradeIntent]` | `operator.add` | 决策节点追加 |
| `errors` | `list[str]` | `operator.add` | 全局错误总线 |
| `account` | `AccountState \| None` | 替换 | 每周期整体刷新 |
| `has_actionable_intent` | `bool` | 替换 | 控制条件边路由 |
| `cycle` | `int` | 替换 | 迭代计数 |

**设计原则：** list 字段使用 `Annotated[list, operator.add]`，每个节点只返回自己产出的新项目，LangGraph 在合并阶段自动拼接，节点之间不需要感知彼此的输出。

---

## 3. Step 2 — 四节点多 Agent DAG

### DAG 拓扑

```
┌──────────────┐    prices, current_price
│  Miner_Agent │ ──────────────────────────►┐
└──────────────┘                            │
                                    ┌───────▼──────┐    signal, bands
                                    │  Alpha_Agent │ ──────────────────►┐
                                    └──────────────┘                    │
                                                               ┌────────▼────────┐    risk report
                                                               │   Risk_Agent    │ ──────────────►┐
                                                               └─────────────────┘                │
                                                                                         ┌────────▼──────┐
                                                                                         │ Orchestrator  │ ──► END
                                                                                         └───────────────┘
```

### 节点职责详述

#### Miner_Agent（`src/agents/miner.py`）

- 调用 `ccxt.<exchange>.fetch_ohlcv()` 拉取最近 `bb_window + 20` 根 1 分钟 K 线
- 环境变量无 API Key 时自动降级为几何随机游走模拟，不阻塞下游
- CCXT 抛异常时同样降级并写入 error bus

#### Alpha_Agent（`src/agents/alpha.py`）

布林带均值回归策略，使用 Python 标准库 `statistics`（零 C 依赖）：

```
middle = SMA(window_prices)
sigma  = sample_stdev(window_prices)
upper  = middle + std_mult × sigma
lower  = middle − std_mult × sigma

price < lower  →  BUY   （超卖，预期均值回归上行）
price > upper  →  SELL  （超买，预期均值回归下行）
否则           →  HOLD
```

#### Risk_Agent（`src/agents/risk.py`）

| 规则 | 参数 | 说明 |
|---|---|---|
| 头寸上限 | `risk_cap = 10%` | `max_notional = equity × risk_cap` |
| 数量计算 | 贴近上限 | `qty = round(max_notional / price, 6)` |
| 止损 | `−2%` | `SL = price × 0.98`（BUY）|
| 止盈 | `+4%` | `TP = price × 1.04`（BUY）|
| R/R 比 | `2 : 1` | 盈亏比始终固定 |
| 硬拒绝 | price ≤ 0 或 equity ≤ 0 | 写入 error bus，不生成订单 |

数量始终被 **裁剪**（clipped）到上限，而不是拒绝——保证在风控范围内尽量成交。

#### Orchestrator（`src/agents/orchestrator.py`）

三重门控，任一不通则输出 `final_order = None`：

```
Gate 1: signal ≠ "HOLD"
Gate 2: risk.approved is True
Gate 3: price > 0  AND  qty > 0
```

通过后生成订单 JSON 并同步调用 `generate_witness()` 产出 ZK 公共输入。

### `PipelineState` 字段一览

```python
class PipelineState(TypedDict):
    # 配置（入口设置）
    symbol, exchange, total_equity, risk_cap, bb_window, bb_std

    # Miner 输出
    prices: list[float]
    current_price: float
    fetched_at: int

    # Alpha 输出
    bands: Optional[BollingerBands]
    signal: Literal["BUY", "SELL", "HOLD"]
    signal_reason: str

    # Risk 输出
    risk: Optional[RiskReport]

    # Orchestrator 输出
    final_order: Optional[dict]
    witness: Optional[dict]

    # 错误总线
    errors: Annotated[list[str], operator.add]
```

---

## 4. Step 3 — Witness 生成器（ZK 公共输入）

### 文件：`src/privacy/witness_generator.py`

#### ZK-Proof 角色

```
┌─────────────────────────────────────────────────────────┐
│  私有 Witness（仅证明者持有）                              │
│    · 完整价格序列（raw prices）                           │
│    · 策略超参数                                           │
│    · 交易所凭证                                           │
├─────────────────────────────────────────────────────────┤
│  公共输入 Public Inputs（本模块产出，验证者可见）           │
│    · market_snapshot  — 市场状态承诺                      │
│    · risk_params      — 风控规则参数                      │
│    · decision_summary — 最终交易决策                      │
│    · decision_hash    — 决策的 SHA-256 承诺               │
│    · witness_hash     — 整体完整性封印                     │
└─────────────────────────────────────────────────────────┘
```

电路将证明：
*"我知道价格序列 P，使得 SHA-256(P) == `prices_commitment`，且对 P 运行布林带策略（使用公开的 risk_params）后，产生的决策哈希等于 `decision_hash`"*——无需泄露 P 本身。

#### Witness 结构

```
Witness
├── witness_version        "1.0.0"
├── created_at             Unix ms
│
├── market_snapshot
│   ├── symbol / exchange
│   ├── current_price
│   ├── prices_commitment  SHA-256(完整价格序列)
│   ├── prices_count
│   ├── bb_upper / bb_middle / bb_lower / bb_bandwidth
│   ├── signal / signal_reason
│   └── fetched_at
│
├── risk_params
│   ├── total_equity / risk_cap / max_allowed_notional
│   ├── stop_loss_pct       0.02
│   └── take_profit_pct     0.04
│
├── decision_summary
│   ├── action / order_type / quantity
│   ├── entry_price / stop_loss / take_profit
│   └── notional / confidence
│
├── decision_hash    SHA-256(canonical decision_summary)
└── witness_hash     SHA-256(完整 Witness 除自身)  ← 完整性封印
```

#### 哈希链

```
prices list  ──SHA-256──►  prices_commitment  （在 market_snapshot 中）
decision_summary  ──SHA-256──►  decision_hash
{market_snapshot + risk_params + decision_summary + decision_hash}  ──SHA-256──►  witness_hash
```

`final_order["witness_hash"]` 与 `witness["witness_hash"]` 相同——任何事后篡改都会破坏哈希链。

#### 字段元素编码（`witness_to_field_elements`）

将 Witness 扁平化为 **24 个非负整数**，可直接传入 snarkjs / bellman public input：

| 索引 | 来源 | 编码 |
|---|---|---|
| 0 | `current_price` | `× 10^8` |
| 1–4 | BB 三轨 + bandwidth | `× 10^8` / `× 10^8` |
| 5–6 | `prices_count` / `fetched_at` | 原值 |
| 7–8 | `prices_commitment` lo/hi | 128-bit 肢 |
| 9–13 | risk_params 五字段 | `× 10^8` / `× 10^8` |
| 14–19 | decision_summary 六字段 | `× 10^8` |
| 20–23 | `decision_hash` + `witness_hash` lo/hi | 128-bit 肢 |

---

## 5. 数据流全景

```
环境变量 / 配置
      │
      ▼
[Miner_Agent]
  · CCXT fetch_ohlcv → prices[]
  · 无 Key → 几何随机游走降级
      │  prices, current_price, fetched_at
      ▼
[Alpha_Agent]
  · compute_bands(prices[-20:])
  · price vs lower/upper → signal
      │  bands, signal, signal_reason
      ▼
[Risk_Agent]
  · max_notional = equity × risk_cap
  · qty = max_notional / price
  · SL = price × 0.98  |  TP = price × 1.04
      │  RiskReport(approved, qty, notional, SL, TP)
      ▼
[Orchestrator]
  · 三重门控
  · generate_witness(...)  ← src/privacy/witness_generator.py
  · 输出 final_order + witness
      │
      ▼
Layer 2（见下方）
```

---

## 6. 安装与运行

```bash
# 安装依赖
pip install -r requirements.txt

# 运行 pipeline（模拟模式，无需 API Key）
python run_agents.py

# 自定义参数
python run_agents.py --symbol ETH/USDT --equity 25000 --risk-cap 0.05

# 运行所有测试
pytest tests/ -v

# 只跑 BUY 集成测试
pytest tests/layer1/test_buy_flow.py -v
```

### 接入真实交易所

在 `.env`（从 `.env.example` 复制）中填写 API Key：

```env
BINANCE_API_KEY=your_key
BINANCE_SECRET=your_secret
```

`Miner_Agent` 检测到 Key 存在后自动切换至 live 模式，其余节点无需改动。

---

# ── LAYER 2 ──────────────────────────────────────────────────────────────────

## 7. Layer 2 项目结构

```
CipherMesh/
├── run_agents.py                       # 入口（已升级：异步 + httpx Layer-2 派发）
│
├── src/
│   └── layer2_cow/                     # CoW 执行层包
│       ├── __init__.py                 # 公共 API 导出
│       ├── models.py                   # Pydantic v2 数据模型
│       ├── engine.py                   # CowEngine + BatchAuctionEngine
│       ├── app.py                      # FastAPI 网关 + 后台 Ticker
│       └── ledger.py                   # 双向账本 + 审计日志
│
└── tests/
    └── test_full_loop.py               # Layer 1→2 全链路集成测试（8 用例）
```

### 新增依赖（`requirements.txt`）

```
fastapi>=0.111.0
uvicorn[standard]>=0.29.0
polars>=0.20.0
scipy>=1.13.0
httpx>=0.27.0
```

---

## 8. 数据模型（`models.py`）

Layer 2 拥有两条并行的模型管线：

### 管线 A — CoW 订单簿（`CowEngine` 使用）

| 模型 | 职责 |
|---|---|
| `InboundOrder` | Layer-1 Orchestrator 下发的挂单；含 `witness_hash`、止损/止盈、到期时间 |
| `MatchedPair` | 一次 CoW 撮合结果；清算价 = 两端限价均值；记录买卖双方 CoW 盈余 |
| `Settlement` | 一轮批次结算汇总；含所有 `MatchedPair` 与未成交订单 ID |
| `FillReceipt` | 向每笔成交方发出的确认收据；携带原始 `witness_hash` |

### 管线 B — 批量拍卖（`BatchAuctionEngine` 使用）

| 模型 | 职责 |
|---|---|
| `Intent` | 代理人交易意图；轻量（无订单生命周期状态）；必须携带 `witness_hash` |
| `Batch` | 一轮结算窗口内的 Intent 集合；自动生成 `batch_id` |
| `NetExposure` | 内部轧差后的净残余方向头寸；`side=None` 表示完全平衡 |
| `MatchResult` | 批量拍卖摘要：`matched_volume`、`clearing_price`、`net_exposure` |

### 通用枚举

```python
class OrderSide(str, Enum):
    BUY  = "BUY"
    SELL = "SELL"

class OrderStatus(str, Enum):
    PENDING | MATCHED | PARTIAL | EXPIRED | CANCELLED
```

### Pydantic v2 关键设计

- `model_validator(mode="after")`：`InboundOrder` 在构造后将 `remaining_qty` 初始化为 `quantity`
- `validate_assignment=True`：引擎修改 `status`、`filled_qty`、`remaining_qty` 时触发字段级校验
- 所有数量字段使用 `Field(gt=0)` 或 `Field(ge=0.0)` 约束，拒绝非法输入

---

## 9. 撮合引擎（`engine.py`）

### 9.1 CowEngine — 贪心配对撮合

**算法（逐笔配对，per-pair 清算价）：**

```
1. 将代办队列按 symbol 分成买单（降价序）/ 卖单（升价序）
2. 双指针遍历：buy.limit_price >= sell.limit_price → 存在撮合区间
3. clearing_price = (buy.limit_price + sell.limit_price) / 2
4. fill_qty = min(buy.remaining_qty, sell.remaining_qty)
5. 更新双方 filled_qty、remaining_qty、status（MATCHED/PARTIAL）
6. 发出 MatchedPair + FillReceipt（均携带 witness_hash）
7. 循环直至无重叠
```

**CoW 盈余（Surplus）：**

```
buy_surplus  = (buy.limit_price  − clearing_price) × fill_qty
sell_surplus = (clearing_price   − sell.limit_price) × fill_qty
```

双方均优于各自限价——这是暗池的核心价值主张。

**辅助方法：**

- `order_book_df(symbol)` → polars DataFrame：实时订单簿视图，供监控使用

### 9.2 BatchAuctionEngine — 均衡价格批量拍卖

与 CowEngine 的区别：**单一均衡价**，而非逐对清算。

**算法（5 步）：**

```
1. intents_to_df()       — 将 Intent 列表物化为带类型的 polars DataFrame
2. _build_curves()       — 在所有候选价格（限价的并集）处评估供需曲线
                            demand(P) = Σ 买方 amount，其中 limit_price ≥ P
                            supply(P) = Σ 卖方 amount，其中 limit_price ≤ P
                            volume(P) = min(demand(P), supply(P))
3. _find_clearing_price() — P* = 成交量最大化价格区间的中点
4. _allocate_fills()     — 在 P* 处按比例分配：约束侧 100%，另一侧 Pro-Rata
5. _net_exposure()       — 残余未成交量 → NetExposure → 转发 Layer 3
```

**Pro-Rata 分配规则：**

```
供给约束（buy_total > sell_total）:
  → 卖方全部成交（100%），买方按 amount 份额比例分配
需求约束（sell_total > buy_total）:
  → 买方全部成交（100%），卖方按 amount 份额比例分配
```

**示例场景（集成测试中验证）：**

```
agent_1: BUY  5 ETH @ 3200   agent_2: BUY  5 ETH @ 3150
agent_3: SELL 2 ETH @ 2800   agent_4: SELL 2 ETH @ 2900   agent_5: SELL 1 ETH @ 3000

供需曲线：
  P=3000 → demand=10, supply=5, volume=5  ← 最大
  P=3150 → demand=10, supply=5, volume=5  ← 最大
  P=3200 → demand=5,  supply=5, volume=5  ← 最大

P* = (3000 + 3200) / 2 = 3100.0

供给约束（10 买 > 5 卖）：
  卖方全部成交：agent_3 → 2.0 ETH，agent_4 → 2.0 ETH，agent_5 → 1.0 ETH
  买方 Pro-Rata（5/10 = 50%）：agent_1 → 2.5 ETH，agent_2 → 2.5 ETH
  NetExposure: BUY 5.0 ETH → 转发 Layer 3
```

**关键数据类：**

```python
@dataclass
class IntentFill:
    agent_id, witness_hash, side
    original_amount, filled_amount, remaining_amount
    fill_price, is_fully_filled

@dataclass
class BatchResult:
    batch_id, clearing_price, matched_volume
    fills: list[IntentFill]
    match_result: MatchResult
```

---

## 10. FastAPI 网关（`app.py`）

### 后台任务架构

FastAPI `lifespan` 在启动时同时创建两个独立 asyncio 任务：

| 任务 | 触发间隔 | 功能 |
|---|---|---|
| `_ticker()` | 60 s | CowEngine 订单簿结算，按 symbol 巡检 |
| `cow_ticker_loop()` | 0.5 s | BatchAuctionEngine 意图拍卖，处理 `intent_queue` |

### `cow_ticker_loop` 核心逻辑

```python
async def cow_ticker_loop() -> None:
    while True:
        await asyncio.sleep(COW_TICK_SECONDS)   # 0.5 s

        # 非阻塞清空队列
        intents = []
        while True:
            try: intents.append(intent_queue.get_nowait())
            except asyncio.QueueEmpty: break

        if not intents:
            continue

        batch  = Batch(intents=intents)
        result = batch_engine.run_batch(batch)
        _batch_results.append(result)

        # 记录清算摘要 + 逐意图成交日志
        await route_net_exposure_to_layer3(result.match_result.net_exposure, result.batch_id)
```

### Layer-3 占位模块

```python
async def route_net_exposure_to_layer3(net_exposure: NetExposure, batch_id: str) -> None:
    if net_exposure.amount < 1e-10:
        return  # 完全平衡，无需路由
    logger.info("layer3_stub: batch_id=%s net_side=%s net_amount=%.8f [待 Layer-3 实现]",
                batch_id, net_exposure.side.value, net_exposure.amount)
```

### HTTP 端点总览

| 方法 | 路径 | 功能 |
|---|---|---|
| `POST` | `/submit_intent` | 入队 Intent（202 Accepted）|
| `GET` | `/batch_results` | 近期 BatchAuctionEngine 结果摘要 |
| `POST` | `/orders` | 接收 Layer-1 InboundOrder（CoW 订单簿）|
| `GET` | `/orders/{id}` | 查询订单状态 |
| `GET` | `/orders/{id}/receipts` | 订单成交收据 |
| `POST` | `/settle/{symbol}` | 手动触发 CoW 结算（管理员）|
| `GET` | `/settlements` | 近期结算列表 |
| `GET` | `/settlements/{id}` | 单次结算详情 |
| `GET` | `/ledger/snapshot` | 账本全量快照 |
| `GET` | `/ledger/audit` | 审计日志（可过滤账户）|
| `GET` | `/ledger/pnl/{account}` | 账户 PnL 统计 |
| `GET` | `/health` | 存活探针 |

### 全局单例

```python
cow_engine    = CowEngine()
batch_engine  = BatchAuctionEngine()
ledger        = LedgerState()
intent_queue: asyncio.Queue[Intent] = asyncio.Queue()
_batch_results: list[BatchResult]   = []
```

### 启动方式

```bash
uvicorn src.layer2_cow.app:app --reload
# 默认监听 http://localhost:8000
```

---

## 11. 账本系统（`ledger.py`）

`LedgerState` 实现双向记账，以 settlement 为原子写入单元。

### 核心数据结构

```python
_balances:    dict[str, dict[str, float]]   # account → {asset → balance}
_positions:   dict[str, dict[str, float]]   # account → {symbol → net_qty}
_realised_pnl: dict[str, dict[str, float]] # account → {symbol → cumulative_pnl}
_audit:       list[dict]                    # 不可变审计日志条目
_applied:     set[str]                      # 已处理 settlement_id（幂等保护）
```

### `apply_settlement` 语义

- **幂等**：同一 `settlement_id` 第二次传入直接返回
- **BUY**：消耗 quote 资产（USDT），增加 base 资产（ETH/BTC）
- **SELL**：消耗 base 资产，增加 quote 资产
- CoW 盈余（`surplus`）直接累加到 `realised_pnl`，代表相对限价的节省额

### 分析接口

| 方法 | 返回 | 说明 |
|---|---|---|
| `snapshot()` | `dict` | 余额 + 净持仓 + 累计 PnL 全快照 |
| `audit_df(account?)` | `pl.DataFrame` | polars 审计日志，可按账户过滤 |
| `pnl_stats(account)` | `dict` | 分布统计：`count / mean / std / skew / total`（scipy.stats）|

---

## 12. Layer 1 → Layer 2 集成（`run_agents.py`）

Layer-1 流水线运行结束后，`Orchestrator` 产出的 `final_order` 通过 `httpx` 异步派发到 Layer-2 `/submit_intent`：

```python
async def _dispatch_intent(order: dict, layer2_url: str) -> dict:
    payload = {
        "agent_id":    order.get("symbol", "layer1_agent"),
        "side":        order["action"],           # "BUY" / "SELL"
        "amount":      order["quantity"],
        "limit_price": order["entry_price"],
        "witness_hash": order["witness_hash"],    # ZK 完整性链保留
    }
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.post(f"{layer2_url}/submit_intent", json=payload)
        resp.raise_for_status()
        return resp.json()
```

### 字段映射

| Layer-1 字段 | Layer-2 Intent 字段 |
|---|---|
| `symbol` | `agent_id` |
| `action` (BUY/SELL) | `side` |
| `quantity` | `amount` |
| `entry_price` | `limit_price` |
| `witness_hash` | `witness_hash` |

### 新增 CLI 参数

```bash
python run_agents.py --layer2-url http://localhost:8000   # 默认值
python run_agents.py --no-dispatch                        # 仅打印，跳过 HTTP 派发
```

**错误处理：**
- `httpx.ConnectError` → 提示用户启动 Layer-2 服务
- `httpx.HTTPStatusError` → 打印 HTTP 状态码与响应体
- Layer-2 不可达不影响 Layer-1 流水线正常运行

---

## 13. 集成测试（`test_full_loop.py`）

### 测试场景

5 个代理人在同一 500 ms 窗口内提交冲突意图：

```
agent_1: BUY  5 ETH @ 3200   (高出价)
agent_2: BUY  5 ETH @ 3150   (中出价)
agent_3: SELL 2 ETH @ 2800   (愿意卖)
agent_4: SELL 2 ETH @ 2900   (愿意卖)
agent_5: SELL 1 ETH @ 3000   (愿意卖)

总买需求: 10 ETH    总卖供给: 5 ETH
```

### 预期结果

```
供需曲线交叉：体积最大化区间 [3000, 3200] → P* = 3100.0
匹配量：5 ETH（供给约束）
卖方全部成交：agent_3=2.0, agent_4=2.0, agent_5=1.0
买方 Pro-Rata：agent_1=2.5, agent_2=2.5
NetExposure：BUY 5.0 ETH → 转 Layer-3
```

### 8 个测试用例

| 用例 | 验证点 |
|---|---|
| `test_full_loop_submit_and_drain` | 5 个意图全部入队并在一个 tick 内清空 |
| `test_full_loop_clearing_price` | `clearing_price == 3100.0`（误差 < 1e-6）|
| `test_full_loop_matched_volume` | `matched_volume == 5.0` |
| `test_full_loop_net_exposure` | `net_side == "BUY"` 且 `net_amount == 5.0` |
| `test_full_loop_sellers_fully_filled` | 三位卖方均 100% 成交，`remaining == 0` |
| `test_full_loop_buyers_prorata` | 两位买方各成交 2.5 ETH，`fill_price == 3100.0` |
| `test_full_loop_volume_conservation` | 买方总成交 == 卖方总成交 == `matched_volume`（CoW 守恒）|
| `test_full_loop_witness_hash_preserved` | 原始 `witness_hash` 在 `IntentFill` 中完整保留 |

### 测试技术要点

```python
# 进程内 ASGI 传输，无需真实端口
transport = ASGITransport(app=app)

# 手动控制 ticker，精确触发一次拍卖
ticker = asyncio.create_task(cow_ticker_loop())
await asyncio.sleep(COW_TICK_SECONDS + 0.25)  # 等待一个 tick

# 状态隔离：每次测试清空模块级全局状态
_batch_results.clear()
while not intent_queue.empty():
    intent_queue.get_nowait()
```

**测试运行结果：8 passed in 7.53s**

```bash
pytest tests/test_full_loop.py -v
```

---

## 14. Layer 2 数据流全景

```
Layer 1 Orchestrator
  │  final_order（含 witness_hash）
  │  httpx POST /submit_intent
  ▼
┌─────────────────────────────────────────────────────────────────┐
│                    FastAPI Gateway (app.py)                      │
│                                                                 │
│  intent_queue (asyncio.Queue)                                   │
│       │                                                         │
│       │  每 0.5 s，cow_ticker_loop() 非阻塞清空                  │
│       ▼                                                         │
│  BatchAuctionEngine.run_batch()                                 │
│       │                                                         │
│       │  1. intents_to_df()    — polars DataFrame               │
│       │  2. _build_curves()    — 供需曲线                        │
│       │  3. _find_clearing_price() — P* = 均衡价               │
│       │  4. _allocate_fills()  — Pro-Rata 成交分配              │
│       │  5. _net_exposure()    — 残余方向头寸                    │
│       ▼                                                         │
│  BatchResult（clearing_price, matched_volume, fills[]）         │
│       │                    │                                    │
│       │                    └──► _batch_results[]（GET /batch_results）
│       ▼                                                         │
│  route_net_exposure_to_layer3()                                 │
│       │  [Layer-3 占位：仅记录日志]                              │
│       ▼                                                         │
│  Layer 3（外部流动性路由，待实现）                               │
└─────────────────────────────────────────────────────────────────┘

并行运行：
  _ticker() 每 60 s 对 BTC/USDT + ETH/USDT 执行 CowEngine 订单簿结算
  → MatchedPair + FillReceipt → LedgerState.apply_settlement()

witness_hash 完整性链：
  Layer-1 ZK Witness
    └──► Intent.witness_hash
          └──► IntentFill.witness_hash
                └──► BatchResult.fills[*].witness_hash
                      └──► ShredFragment.parent_batch（Layer-3 追溯链）
```

---

# ── LAYER 3 ──────────────────────────────────────────────────────────────────

## 15. Layer 3 项目结构

```
src/layer3_stealth/
├── __init__.py
├── shredder.py      # 订单粉碎机：高斯拆单 + 指数时间戳
├── noise.py         # 噪音注入器：反向诱导单 + mix_orders 合并
└── dispatcher.py    # 隐身分发器：HD 钱包派生 + 异步执行循环
```

**定位**：接收 Layer 2 `BatchAuctionEngine` 产出的残余净头寸（`NetExposure`），将其拆碎后以链上不可追踪的方式分发到外部流动性池（Uniswap V3 / 1inch）。

---

## 16. 数据模型

### ShredFragment（碎单）

```python
@dataclass
class ShredFragment:
    fragment_id:    str        # UUID v4
    parent_batch:   str        # 来源 batch_id，供追溯
    side:           OrderSide  # BUY | SELL
    amount:         float      # 本片基础资产数量
    execution_time: int        # 计划执行时间（Unix-ms）
    lot_index:      int        # 在拆单序列中的序号（0-based）
```

### NoiseFragment（噪音单）

```python
@dataclass
class NoiseFragment:
    fragment_id:    str
    parent_batch:   str
    side:           OrderSide  # 永远与真实方向相反
    amount:         float      # 极小额：U(1%,5%) × mean(真实碎单)
    execution_time: int
    lot_index:      int
    is_noise:       bool = True
```

### DispatchResult（执行结果）

```python
@dataclass
class DispatchResult:
    fragment_id:   str
    lot_index:     int
    side:          str          # "BUY" | "SELL"
    amount:        float
    from_address:  str          # HD 派生的发件地址
    is_noise:      bool
    success:       bool
    tx_hash:       str | None   # 链上交易哈希；mock 模式为伪造值
    error:         str | None
    dispatched_at: int          # 实际发送时刻（Unix-ms）
```

---

## 17. shredder.py — 订单粉碎机

### 设计动机

单笔大额残余订单直接上链会暴露方向和规模。OrderShredder 用两个随机化手段使碎单流在统计上与散户自然流量无异：

| 维度 | 机器人特征（可识别） | OrderShredder 输出 |
|------|-------------------|--------------------|
| 每片大小 | 等额切割 | 半正态分布，高度参差 |
| 时间间隔 | 等间距 | 泊松到达（指数间隔） |

### 核心算法

**高斯拆单** `_gaussian_split(total, n)`

```
1. 从 |N(0,1)| 抽取 n 个正权重，归一化得到比例 fracs
2. amounts = fracs × total
3. 将低于 min_lot_size 的片段钳制到下限；
   超出下限的成本从大片段按比例扣除以守恒总量
4. 对最大片段做浮点修正：amounts[max_idx] += total - sum(amounts)
   确保 sum(amounts) == total（误差 < 1e-9）
```

**指数时间戳** `_exponential_times(base_ms, n)`

```
gaps  ~ Exp(mean_interval_ms)
times = base_ms + cumsum(gaps)   → 严格单调递增
```

`_effective_n()` 在 `min_lot_size × n > total` 时自动缩减片数，防止下限约束使拆单不可行。

### 接口

```python
shredder = OrderShredder(
    min_lot_size=0.01,       # 最小成交单位（ETH）
    num_fragments=7,         # 目标片数
    mean_interval_ms=300,    # 平均间隔（ms）
    seed=42,                 # 可选，复现性
)
frags = shredder.split_order(net_exposure, batch_id="batch-001")
```

---

## 18. noise.py — 噪音注入器

### 设计动机

即使碎单大小随机，连续多笔同方向单出现在链上，方向性聚类算法仍能将其归入同一主体。插入反向微额"诱导单"可打断链上的方向自相关信号。

### 三个随机化维度

| 维度 | 取值方式 |
|------|---------|
| 噪音片数 | `ceil(n_real × U(5%, 12%))` 每次重抽，无固定密度 |
| 每片数量 | `U(1%, 5%) × mean(真实碎单均值)` |
| 执行时间 | `U[min_real_time, max_real_time]`，散布在真实执行窗口内部 |

噪音方向**永远与真实方向相反**（BUY ↔ SELL），噪音名义价值占真实交易量 < 0.25%，存在于链上 tape 但不影响头寸。

### mix_orders 合并函数

```python
def mix_orders(real_fragments, noise_fragments) -> list[AnyFragment]:
    combined = list(real_fragments) + list(noise_fragments)
    combined.sort(key=lambda f: (f.execution_time, isinstance(f, NoiseFragment)))
    return combined
```

时间戳相同时真实单优先于噪音单，避免反向诱导单先于第一笔真实单出现在链上（否则形成短暂反向信号）。

---

## 19. dispatcher.py — 隐身分发器

### 设计动机

即使大小和时间都随机化，若所有碎单来自同一钱包，链上图分析仍可通过 `from` 字段将其串联。StealthDispatcher 为每一片碎单分配一个独立的 BIP-44 派生地址。

### HDWalletPool — HD 钱包派生

```
路径：m/44'/60'/0'/0/{lot_index}

每个 lot_index 推导一个叶子地址，私钥在内存中推导 → 签名 → 释放，不落盘。
同一批次内 lot_index 到地址的映射固定（缓存），跨批次使用新的 Pool 实例。
```

```python
pool = HDWalletPool(mnemonic)
account = pool.derive(lot_index)   # eth_account.LocalAccount
```

`Account.enable_unaudited_hdwallet_features()` 在模块级调用，解锁 BIP-44 推导。

### execution_loop — 异步执行循环

```python
async def execution_loop(self, fragments) -> list[DispatchResult]:
    w3 = AsyncWeb3(AsyncHTTPProvider(self._rpc_url))
    tasks = [asyncio.create_task(self._dispatch_one(frag, w3)) for frag in fragments]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    ...
```

所有碎单**并发调度**，各自 `asyncio.sleep` 等到自己的 `execution_time` 再提交，互不阻塞。

`_dispatch_one` 内部流程：

```
1. pool.derive(lot_index)  → 派生专属账户
2. sleep(max(0, execution_time - now_ms) / 1000)
3. router.execute(fragment, account, w3, ...)  → tx_hash
4. 返回 DispatchResult
```

### 三种路由后端

| backend | 说明 |
|---------|------|
| `mock` | 返回 `0x{uuid}{uuid[:8]}` 伪造哈希，不需要 RPC，用于 CI/测试 |
| `uniswap`（默认） | 调用 Uniswap V3 SwapRouter02 `exactInputSingle`，构建原始交易、签名、广播 |
| `1inch` | 先向 1inch 链下 API 请求最优路由 calldata，再调 AggregationRouterV6 广播 |

**路由合约地址（Ethereum mainnet）**

```
Uniswap V3 SwapRouter02  : 0x68b3465833fb72A70ecDF485E0e4C7bD8665Fc45
1inch AggregationRouterV6: 0x111111125421cA6dc452d289314280a0f8842A65
```

### 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `MNEMONIC` | BIP-39 助记词（非 mock 模式必填） | — |
| `WEB3_RPC_URL` | HTTP(S) RPC 端点 | `http://localhost:8545` |
| `SWAP_BACKEND` | `uniswap` \| `1inch` \| `mock` | `uniswap` |
| `TOKEN_IN` | 输入 ERC-20 地址 | USDC |
| `TOKEN_OUT` | 输出 ERC-20 地址 | WETH |
| `SLIPPAGE_BPS` | 最大滑点（基点） | `50`（0.5%） |
| `UNISWAP_FEE_TIER` | Uniswap V3 手续费档位 | `3000`（0.3%） |

---

## 20. E2E 集成测试（test_cipher_mesh_e2e.py）

`tests/integration/test_cipher_mesh_e2e.py` — 9 个测试串联完整流水线，最终产出 `tests/integration/e2e_report.md`。

### 执行流程

| 测试 | 阶段 | 内容 |
|------|------|------|
| test_01 | L1 ZK | 验证 6 个 ZK 制品文件存在（onnx / compiled / settings / pk / vk / srs） |
| test_02 | L1 ZK | 为 5 个 Intent 各生成一个 ZK 证明（∼1.3s/个，∼24 KB/个） |
| test_03 | L2 | 构造 5 个 Intent（3 BUY + 2 SELL），存入 `_intents` |
| test_04 | L2 ZK 门卫 | Patch app 模块全局变量，调 `_verify_zk_proof_sync` 验证 5/5 证明通过 |
| test_05 | L2 撮合 | `BatchAuctionEngine` 均衡价 2805.0，匹配 1 ETH，残余 BUY 0.6 ETH |
| test_06 | L2 账本 | persist → rehydrate，4 条 AuditRow 写入并从 SQLite 完整恢复，余额误差 < 1e-9 |
| test_07 | L3 拆单+噪音 | 7 个高斯碎单（总量守恒、CV=0.67、严格单调时间戳）+ 1 个反向噪音单（0.46% 体量） |
| test_08 | L3 分发 | mock 路由 8 笔全成功，7 个唯一 HD 地址，全部 tx_hash 以 `0x` 开头 |
| test_09 | 报告 | 写出 `e2e_report.md`，含统计数据和 Layer 3 行为说明 |

**最终结果：9 passed in 16.07s**

---

## 21. Layer 3 数据流全景

```
BatchAuctionEngine
  │  NetExposure（残余方向 + 数量）
  ▼
┌─────────────────────────────────────────────────────────────────────┐
│                      Layer 3 Stealth Pipeline                       │
│                                                                     │
│  OrderShredder.split_order()                                        │
│    │  高斯拆单（n 个 ShredFragment）                                 │
│    │  指数时间戳（泊松到达，严格单调递增）                             │
│    │  min_lot_size 保底 + 总量精确守恒                               │
│    ▼                                                                │
│  NoiseGenerator.generate()                                          │
│    │  n_noise = ceil(n_real × U(5%,12%))                            │
│    │  amount  = U(1%,5%) × mean(real_amounts)                       │
│    │  time    ~ Uniform[t_min_real, t_max_real]                     │
│    │  side    = 反向（BUY↔SELL）                                     │
│    ▼                                                                │
│  mix_orders()                                                       │
│    │  按 (execution_time, is_noise) 排序                             │
│    │  → list[ShredFragment | NoiseFragment]                         │
│    ▼                                                                 │
│  StealthDispatcher.execution_loop()                                 │
│    │  ┌──────────────────────────────────────┐                      │
│    │  │  per fragment（并发 asyncio.Task）    │                      │
│    │  │  HDWalletPool.derive(lot_index)       │                      │
│    │  │    → BIP-44 m/44'/60'/0'/0/{i}        │                      │
│    │  │    → 唯一发件地址                      │                      │
│    │  │  asyncio.sleep(until execution_time)  │                      │
│    │  │  router.execute()                     │                      │
│    │  │    mock    → 伪造 tx_hash             │                      │
│    │  │    uniswap → SwapRouter02.exactInputSingle │                 │
│    │  │    1inch   → API calldata + RouterV6  │                      │
│    │  └──────────────────────────────────────┘                      │
│    ▼                                                                 │
│  list[DispatchResult]                                               │
│    每条记录：fragment_id / from_address / tx_hash / is_noise        │
└─────────────────────────────────────────────────────────────────────┘

链上效果：
  • 多个不同地址 → 图分析无法通过 from 字段关联
  • 大小参差（高斯）→ 无法通过数量推断原始头寸
  • 时间泊松 → 无法通过间隔模式识别机器人
  • 反向诱导单 → 打断方向性聚类信号
```

---

# ── 近期改动记录 ──────────────────────────────────────────────────────────────

## A. ZK 验证重构 + LRU 制品缓存

**涉及文件**：`src/layer2_cow/app.py`

**背景**：`ezkl.verify()` 是 CPU 密集型的 Halo2 验证器，在 FastAPI 事件循环线程中直接调用会阻塞整个异步服务器。与此同时，每次验证都让 ezkl 自行从磁盘读取 `settings.json`（2.5 KB）、`vk.key`（75 KB）、`srs.params`（数十 MB），高并发下重复 IO 显著。

**改动要点**：

1. **`asyncio.to_thread()` 卸载**：将写文件 → 验证 → 删文件的完整流程封装为同步函数 `_verify_zk_proof_sync`，通过 `asyncio.to_thread()` 投递到 worker 线程池执行，事件循环全程不阻塞。

2. **LRU 制品缓存**：新增 `@functools.lru_cache(maxsize=4)` 装饰的 `_read_artifact(path: str) -> bytes`，将三个制品文件的字节内容缓存在内存中。`srs.params` 在进程生命周期内只读一次；`maxsize=4` 支持最多 4 套不同的 vk/settings 组合共存，滚动更新 vk 时旧缓存自动 LRU 淘汰。

3. **签名变更**：`_verify_zk_proof_sync(proof_bytes, proof_path)` → `_verify_zk_proof_sync(proof_bytes, run_id)`。函数内部用 `run_id`（`uuid.uuid4().hex`）命名四个独立临时文件，从缓存取字节写入后交给 ezkl；并发请求各写各的副本，消除文件句柄竞争。

---

## B. 碎单 Gas Price 随机扰动

**涉及文件**：`src/layer3_stealth/shredder.py`、`src/layer3_stealth/dispatcher.py`

**背景**：同一批碎单若使用相同的 gas price 提交，链上 mempool 分析可将其识别为同一机器人来源（等额 gas bid 是可检测特征）。

**改动要点**：

1. **新字段 `gas_price_multiplier`**：`ShredFragment` 新增该字段，由 `OrderShredder._gaussian_multipliers()` 在拆单时同步生成，服从 `N(1.0, 0.05)` 窄带正态分布，硬截断到 `[0.5, 2.0]`。默认 ±5% 的波动使每笔碎单的 gas bid 参差不齐，统计上与独立散户提单无异。

2. **`OrderShredder` 新参数**：`gas_price_mean`（默认 1.0）/ `gas_price_std`（默认 0.05），允许按场景调整分布中心和宽度。

3. **Dispatcher 应用乘数**：`_UniswapV3Router` 和 `_OneInchRouter` 在构建交易时，将链上 `base_price` 乘以 `fragment.gas_price_multiplier` 后取整写入 `"gasPrice"` 字段。`_MockRouter` 在日志中记录 `gas_mult` 值。`NoiseFragment` 无此字段，三处路由器均用 `getattr(fragment, "gas_price_multiplier", 1.0)` 安全回退，噪音单始终使用原始 base gas price，不引入额外链上指纹。

---

## C. 异常重启 / 崩溃恢复测试

**涉及文件**：`tests/integration/test_cipher_mesh_e2e.py`

**背景**：`cow_ticker_loop` 在每个 tick 中先调 `apply_settlement()`（写内存）再 `await persist_settlement()`（写 DB）。若进程在两行之间崩溃，内存变动丢失而 DB 无对应记录——重启后 `rehydrate_ledger` 必须精确还原到崩溃前最后一次落盘的状态，不得将未持久化的变动带入新进程。

**改动要点**：

新增 `test_06b_crash_recovery`，使用独立的 `crash_db_url` fixture（写入单独的 `crash_ledger.db`，与 test_06 完全隔离）。

测试精确还原如下崩溃时间线：

```
S1: apply_settlement ✓   persist_settlement ✓   ← 已落盘
S2: apply_settlement ✓   persist_settlement ✓   ← 已落盘
S3: apply_settlement ✓   persist_settlement ✗   ← 崩溃于此（内存已改，DB 未写）
```

通过 `close_db()` 模拟进程终止，`init_db()` + `rehydrate_ledger(fresh)` 模拟重启，执行 5 条断言：

| # | 断言内容 |
|---|---------|
| 1 | `fresh._audit_log` 行数 == S1+S2 填单数，S3 行缺席 |
| 2 | `fresh._applied` 大小为 2，仅含 S1、S2 |
| 3 | S3 的 `settlement_id` 不在 `fresh._applied` 中 |
| 4 | 所有账户余额与"纯 S1+S2"参考账本精确一致（误差 < 1e-9） |
| 5 | S3 参与方的余额变动在 fresh 中完全不存在 |

**测试结果**：全套 10 个测试 10 passed，新增测试耗时在原有基线（16 s）内完成。

# 流动性时钟 —— 从交易所原始 pcap 到报告，CME Globex 期货

[English](README.md) | **简体中文**

> FIN 556（算法市场微观结构，Prof. David Lariviere）· 第 4 组
> **流动性在一天里是怎么移动的？** 我们测量 CME Globex 期货的买卖价差、最优价位深度、订单簿不平衡和已实现波动率在亚洲 / 欧洲 / 美国三个时段的变化——从交易所的原始组播抓包开始，报告里的每个数字都能从本仓库重新生成。

[![管线：MDP 3.0 pcap → 订单簿 → 5 分钟桶](https://img.shields.io/badge/管线-pcap%20%E2%86%92%20book%20%E2%86%92%20buckets-blue)](docs/pipeline.zh-CN.md)
[![测试](https://img.shields.io/badge/测试-61%20个全绿%2C%20不需要数据-brightgreen)](tests/)
[![CI](https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04/actions/workflows/ci.yml/badge.svg)](https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04/actions/workflows/ci.yml)
[![解码器](https://img.shields.io/badge/解码器-140%E2%80%93520%20万包%2F秒(numba)-orange)](src/mdp3/extract.py)
[![语言](https://img.shields.io/badge/docs-EN%20%2B%20%E4%B8%AD%E6%96%87-informational)](README.md)

## 难在哪 —— 以及我们做了什么

| 问题 | 我们的回答 | 在哪 |
|---|---|---|
| **CME MDP 3.0 原始抓包**：zstd 压缩的 pcap，≈388 GB/天，SBE 编码，每 10 分钟文件混装 7 条通道，只有 Feed A | **numba 解码器**一遍完成成帧、过滤、抽取——140 万包/秒，加通道过滤 520 万——只留下我们研究的合约 | [`src/mdp3/extract.py`](src/mdp3/extract.py)、[`schema.py`](src/mdp3/schema.py) |
| **增量流建出来的簿不能盲信**：丢包（没有 Feed B）、每次 Delete 后档位移动、每晚复位 | **按交易所规则建簿**（档位移动、隐含 vs 本体、ChannelReset / BookReset / 快照恢复、按合约追踪 `RptSeq`），**报告覆盖率**而不是假装簿是完整的 | [`src/mdp3/book.py`](src/mdp3/book.py) |
| **"时段"不是写死的 UTC 小时**：样本跨两次夏令时切换 | 按 Tokyo / London / New York **本地现金市场时间**打时段标签，外加 Globex 维护停盘标记 | [`src/mdp3/sessions.py`](src/mdp3/sessions.py) |
| **教授的标准**：可靠、可重复、版本控制的数据处理；每个数字可追溯 | 每层一条命令、确定性输出、61 个不需要数据的测试、人和 AI 智能体都遵守的 [`AGENTS.md`](AGENTS.md) | [`src/pipeline/`](src/pipeline/)、[`tests/`](tests/)、[`AGENTS.md`](AGENTS.md) |

```mermaid
flowchart LR
    A["/db_pcaps/glbx_pcaps/*.pcap.zst<br/>Feed A · 7 通道 · 388 GB/天"] -->|inventory| B["文件里的通道与模板"]
    A -->|extract · numba| C["entries/*.npz<br/>只留目标合约"]
    C -->|建簿 · 带覆盖率| D["盘口事件流<br/>+ 不可信区间"]
    D -->|5 分钟桶| E["buckets/*.parquet<br/>价差 · 深度 · 不平衡 · RV · 成交量 · 时段"]
    E --> F["分析与图<br/>（流动性时钟）"] --> G["report & slides"]
```

<details>
<summary><b>底层长什么样</b>：一个 CME MDP 3.0 包的结构（schema id 1, v13）—— 点开</summary>

```
pcap 记录 ──▶ Ethernet(14) ──▶ IPv4 ──▶ UDP(8) ──▶ MDP 3.0 包
                                                ┌─ 包头 12 B：MsgSeqNum u32 | SendingTime u64（纳秒）
                                                ├─ 消息 1：MsgSize u16 · SBE 头 8 B（blockLength, templateId, schemaId, version）· 正文
                                                │    模板 46  MDIncrementalRefreshBook46   根块 11 B + 组 NoMDEntries（每条目 32 B：
                                                │             价 · 量 · SecurityID · RptSeq · NumberOfOrders · MDPriceLevel · 动作 · 类型）
                                                │    模板 48  MDIncrementalRefreshTradeSummary48（按价聚合的成交）
                                                │    模板 4   ChannelReset4（ApplID = 通道号）· 模板 30 SecurityStatus30 · 模板 52 SnapshotFullRefresh52
                                                └─ 消息 2 …
```
通道 = UDP 目的端口 − 14000。价格是 int64 尾数、指数恒为 −9。字段偏移从 CME 官方 `templates_FixBinary.xml` 推导，不手写。
</details>

## 数据（只读，在实验室 VM 上）

2025-02-01 → 04-30，特意覆盖 2/28（泽连斯基访美）和 4/2（"Liberation Day"）两个压力窗口。

| 通道 | 端口 | 上面交易什么 | 状态 |
|---|---|---|---|
| **310** | 14310 | E-mini S&P 500（ES、MES） | ES = SecurityID 5002，两天价格核验 |
| **382** | 14382 | NYMEX 原油及成品油：CL、HO、RB、BZ | 在抓包里；CL 的 ID 待确认 |
| **344** | 14344 | CBOT 国债：ZF、ZN、ZB、UB | ZF = 42002219 |
| **318** | 14318 | 除 ES 外的股指期货：NQ、YM、RTY、MES、比特币、日经 | NQ / YM / BTC 价格核验 |
| **386** | 14386 | 天然气及其他非原油能源期货（NG） | 在抓包里：2025-02-03 15:00 UTC 文件中有 265,621 个包 |
| **360** | 14360 | COMEX 期货：GC、SI、HG | 在抓包里：该文件中 312,296 个包 |
| **314** | 14314 | 外汇期货：6E、6J、6A、6B、6C、6S | 在抓包里：该文件中 660,258 个包 |
| 312 / 340 / 316 / 326 / 342 | 14312 / … | CME 利率期货；CBOT 与 CME 商品期货；加密货币期货；CBOT 股指期货 | 有，不研究 |

这份抓包是**完整的 Globex 行情**：对 2025-02-03 15:00 UTC 文件跑 `run_all inventory` 列出 55 条通道（各品种的期货和期权都有；仅 311 上的 ES 期权就占该文件 5,040 万个包的 16.8%）。12/1 那条"只录了 7 条通道、天然气和 COMEX 没录"的记录是错的——它来自对着截图读的几个包。不要再引用。

范围（12/1 计划冻结）：**ES、CL、一个利率合约当 Bund 替身**，描述性研究，不找 alpha。
完整地图、SecurityID 和注意事项：[`AGENTS.md §2`](AGENTS.md#2-map)（英文）。

## 时间线

| 日期 | 发生了什么 |
|---|---|
| 10/16 | 第一次组会——方向定了：session-level liquidity clocks，期货，"不找 alpha" |
| 10/27 | 四人到齐，交换能力文档，分工定下 |
| 11/10 | 带数据安全防线的仓库；VM 访问路径打通；课堂红线 |
| 12/1 | 期末周计划；**原始格式解码成功**（MDP 3.0 v13，MBPO 10 档 + MBO）；通道图；**管线 0–3 层建成并测试**；AGENTS.md；双语文档 |
| 12/5–6 | 修复第一批真实数据 bug；ES 全时段抽取完成；学习式建簿验证通过（D15–D20） |
| 12/18–19 | 研究门户（5 个页面）和 Yicheng Yang 的合约规模阶梯研究合并；按教授反馈修改；时段表和比特币时钟结果 |
| 12/19 | 最终提交镜像到课程仓库 `uiuc-fin556-algo-market-micro-fall-2026/group_04` |

## 状态与路线

**最终提交，2026-12-19。**

- ✅ **管道** —— VM 访问 · 格式与通道图 · 解码器 · 学习式建簿 · 5 分钟指标 · 时段标签 · ES 在 2025-03-17 由 ESH5 换月到 ESM5 · 全时段抽取 · 测试 + CI + 数据防线 · 运行手册 · 决策记录 · AGENTS.md · 双语文档
- ✅ **结果** —— 比特币（2025 年 2 月）对比 ES（2025 年 2–4 月）的时段表和流动性时钟：[`docs/results_liquidity_clocks.zh-CN.md`](docs/results_liquidity_clocks.zh-CN.md)
- ✅ **研究门户** —— 五个页面（Executive Signal Matrix、01 CME Contract-Size Ladder、02 Cross-Market Futures、03 Options & Volatility、04 Intraday Liquidity Clocks）和六套主题：[`research-portal/README.md`](research-portal/README.md)（英文）
- ✅ **合约规模阶梯研究** —— Yicheng Yang 的 60 天、21 对合约研究（代码、结果、论文）：[`research/ladders/`](research/ladders/README.zh-CN.md)
- ✅ **教授反馈的修改** —— CME Group 命名、注明 UIUC `/db_pcaps/` 数据来源、美股时段写作 08:30–15:00 CT、中美日期缺口、铜的除增值税基差、领先滞后修正、BTCG5 分布（`918589e`）。`918589e` 对管道的改动暂缓，见 [`docs/decisions.zh-CN.md`](docs/decisions.zh-CN.md) D23。
- 📅 最终提交仓库：[`uiuc-fin556-algo-market-micro-fall-2026/group_04`](https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04)

## 研究门户

交互式门户在 [`research-portal/`](research-portal/)。在仓库根目录运行 `bash research-portal/run_portal.sh`，
打开 http://127.0.0.1:8556（`F1`–`F5` 切换页面，右上角切换六套主题）。CME 的数字全部来自 UIUC `/db_pcaps/` 抓包（2025 年 2–4 月），
仓库里只提交小的汇总 JSON。重建步骤见 [`research-portal/REPLICATION.md`](research-portal/REPLICATION.md)（英文）。

## 团队

| | 分工 |
|---|---|
| **Mohak Tejas Doshi**（组长） | 管道负责人 · 分析 · report 与最终决策 · 对教授 |
| **Jeff —— 李嘉丰** | 数据与 VM · 解码器、建簿、批量抽取 · 仓库 |
| **Yicheng Yang** | 用原始报单独立核查数字 |
| **Winston —— 王梓** | 图和 report 的金融审稿 |

分工详情与会议纪要模板：[`docs/team.zh-CN.md`](docs/team.zh-CN.md)。

## 仓库规则（精简版——全文见 [AGENTS.md](AGENTS.md)）

0. **许可证：MIT**（见 [LICENSE](LICENSE)）——只覆盖我们自己写的代码。行情数据、供应商软件、CME 的 schema 文件不在仓库里，也不在许可范围内；仓库在教授做完数据审计前保持私有。
1. **绝不 commit 行情数据或捐赠/供应商软件**（教授原话："FBI could show up at the door"）。万一发生，不要 force-push，直接告诉教授。
2. **报告里的每个数字都能由这里的脚本重新生成。** 不许手改表格或图。
3. 代码靠 `git pull` 上 VM；不绕 Guacamole；产出放 `/student_work/<netid>/`。

## 快速开始

```bash
git clone https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04.git && cd group_04
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt numba zstandard
python -m pytest tests -q                               # 测试，不需要任何数据文件
git config core.hooksPath .githooks                     # pre-commit：拒绝数据类文件（红线 1）
```

CI（`.github/workflows/ci.yml`）在每次 push / PR 上跑测试和数据防线；桶 Parquet 出来之后，`python scripts/sanity_check.py --parquet <文件>` 一条命令跑完计划里的合理性检查，`python scripts/session_table.py --parquet <文件> --symbol <symbol>` 打印时段表（亚洲 / 欧洲 / 美股时段）。

然后照 [`docs/pipeline.zh-CN.md`](docs/pipeline.zh-CN.md) 走（VM 上从 [`scripts/vm_setup.sh`](scripts/vm_setup.sh) 开始）。
第一批结果和它们背后的命令在 [`docs/results_liquidity_clocks.zh-CN.md`](docs/results_liquidity_clocks.zh-CN.md)（比特币 2025 年 2 月，对比 ES）。

```
├── AGENTS.md          行为守则：红线、地图、分层、智能体规则、状态（英文）
├── src/mdp3/          CME MDP 3.0 解码器（numba）、MBP 建簿、5 分钟指标、时段标签
├── src/pipeline/      命令行：inventory · extract_file · build_buckets · run_all
├── src/analysis/      流动性时钟图 + 时段统计（第 4 层起点）
├── notebooks/         01_liquidity_clocks.py —— 带TODO 的分析起点（百分号脚本）
├── scripts/           vm_setup.sh · check_no_data.py（数据防线）· sanity_check.py · session_table.py
├── .githooks/         跑数据防线的 pre-commit（开启：git config core.hooksPath .githooks）
├── .github/workflows/ CI：每次 push / PR 跑测试 + 数据防线
├── docs/              管道运行手册、决策记录、结果说明、分工、会议纪要
├── research-portal/   研究门户：5 个页面、6 套主题（见 research-portal/README.md）
├── research/ladders/  合约规模阶梯的价格发现研究：代码、结果、论文
├── tests/             pytest，只用合成数据
└── data/              本地占位目录，已 gitignore，永远不进仓库
```

双语约定：英文文件是事实源，`*.zh-CN.md` 是给中文读者的镜像。

# FIN556 Team Project — 流动性时钟（Session-Level Liquidity Clocks）

[English](README.md) | **简体中文**

> 第 4 组 · 研究 CME Globex 期货的流动性（买卖价差、最优价位深度、订单簿不平衡、已实现波动率）在亚洲 / 欧洲 / 美国三个时段之间如何变化。描述性研究，不是交易策略。
> 数据：实验室 VM 上的 CME Globex MDP 3.0 pcap（只读）· Python 3.10+ · 周二晚 + 周末双 checkpoint。

## 🔴 仓库红线（教授 2026-11-10 / 11-17 课堂，不可违反）

1. **绝不 commit 行情数据或捐赠/供应商软件** —— "FBI could show up at the door"（有前例）
2. **报告里的每个数字都能由仓库里的脚本重新生成**，不许手改表格或图
3. 误提交后删除再 push **无效**（git 历史仍在）→ 立刻告诉教授，他帮彻底清洗
4. **禁止绕过 Guacamole 的反向隧道**，VM 上的活在 VM 上干，代码靠 `git pull` 上去
5. 仓库要小：只放代码和文档。`data/`、`*.pcap`、`*.zst`、`*.npz`、`*.parquet` 全在 .gitignore 里，保持这样

完整规则、数据地图、每一层的过关检查都在 [AGENTS.md](AGENTS.md)（英文，动任何东西之前先读，人和 AI 智能体一样）。

## 快速开始

```bash
git clone git@github.com:FIN-556-Group4/fin556-team-project.git && cd fin556-team-project
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt numba zstandard
python -m pytest tests -q                               # 18 个测试，不需要任何数据文件
```

实验室 VM 上改用 [scripts/vm_setup.sh](scripts/vm_setup.sh)（把 `HOME`、venv、clone 都放在 `/student_work/<netid>/`，因为 `/home` 满了）。之后的运行手册在 [docs/pipeline.zh-CN.md](docs/pipeline.zh-CN.md)。

## 目录结构

```
├── AGENTS.md          # 行为守则：红线、地图、分层、智能体规则、状态
├── src/mdp3/          # CME MDP 3.0 解码器（numba）、MBP 建簿、5 分钟桶指标、时段标签
├── src/pipeline/      # 命令行：inventory · extract_file · build_buckets · run_all
├── scripts/           # 一次性脚本（vm_setup.sh 等）
├── notebooks/         # 探索性分析（提交前清输出）
├── docs/              # 管道运行手册、分工、会议纪要、checkpoint
├── tests/             # pytest，只用合成数据
└── data/              # 本地占位目录，已 gitignore，永远不进仓库
```

双语约定：英文文件是事实源，`*.zh-CN.md` 是给中文读者的镜像。改了英文记得同步镜像，或者在 PR 里说明镜像滞后。

## 数据

- CME Globex 原始 pcap（`dc3-glbx-a-*.pcap.zst`，2025-02-01 → 04-30，每文件 7 条通道的 Feed A，≈388 GB/天）在实验室 VM 的 `/db_pcaps/glbx_pcaps/`，只读、永不下载。NASDAQ ITCH 和 IEX DEEP 在同一台 VM 上，本项目不用。
- 管道产出（`entries/*.npz`、`buckets/*.parquet`、`coverage.json`）全部写到 `/student_work/<netid>/`。
- 合约与 SecurityID 见 [AGENTS.md §2](AGENTS.md#2-map)；CL 和 ZN 的 ID 还没定。

## 每周节奏（教授要求）

- **周二晚** checkpoint #1（组长发教授）· **周五/六/日早** checkpoint #2 · 每 **3.5 天**一次全组 check-in
- 组会必须录制，组长写纪要（谁做了什么 / 接下来 3.5 天做什么）——模板在 [docs/team.zh-CN.md](docs/team.zh-CN.md)

## 管道一句话

`pcap.zst → extract（numba，140–500 万包/秒）→ entries/*.npz → MBP 建簿（带覆盖率）→ 5 分钟桶（价差 / 深度 / 不平衡 / RV / 成交量 / 时段标签）→ Parquet → 分析 → report`。0–3 层已完成并测试，4–5 层（分析、report）是下一步。从 [docs/pipeline.zh-CN.md](docs/pipeline.zh-CN.md) 开始。

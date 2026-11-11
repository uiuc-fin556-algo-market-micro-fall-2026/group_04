# FIN556 Team Project

> 数据：Databento（NASDAQ + CME，来源 UIUC Box）· 环境：Python 3.11+ · 汇报：周二晚 + 周末双 checkpoint

## 🔴 仓库红线（教授 2026-11-10 课堂原话）

1. **绝不 commit 行情数据** —— "FBI could show up at the door"（有前例）
2. **绝不 commit 捐赠软件/数据**（Databento 下载物一律留在本地）
3. 误提交后删除再 push **无效**（git 历史仍在）→ 立刻告诉教授，他帮彻底清洗
4. 仓库要小：只放**生成数据的代码**，保证 100% 可复现（deterministic），全自动流水线

## 快速开始

```bash
git clone <repo-url> && cd <repo-name>
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate
pip install -r requirements.txt
```

## 目录结构

```
├── data/          # 本地数据目录（已 gitignore，只保留占位）
├── src/           # 核心代码：数据加载、特征、策略、回测
├── scripts/       # 一次性脚本：下载、清洗、绘图
├── notebooks/     # 探索性分析（输出文件记得清除）
├── docs/          # 团队文档：分工、会议纪要、checkpoint
└── tests/         # 冒烟测试
```

## 数据获取

- CME / NASDAQ 数据在课程 **UIUC Box** 文件夹
- 下载后放入本地 `data/`（**不会**被 git 追踪）
- 用 `scripts/load_data.py` 统一加载接口

## 每周节奏（教授要求）

- **周二晚**：checkpoint #1（组长发教授）
- **周五/六/日早**：checkpoint #2
- 每 **3.5 天**一次全组 check-in
- 组会必须录制 + 组长写纪要（谁做了什么 / 接下来 3.5 天做什么）

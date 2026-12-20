# 团队分工

[English](team.md) | **简体中文**

第 4 组 —— Session-Level Liquidity Clocks。分工按 Mohak 12/1 的期末周计划和各人能力文档；数据这条线必须先跑通，所以写得细一些。

| 成员 | Lane | 交付 |
|---|---|---|
| Mohak Tejas Doshi（组长，mtdoshi2） | 管道负责人、report、最终决策、对教授 | 在桶 Parquet 上做分析（第 4 层）、report + slides（第 5 层）、checkpoint、sit-rep |
| Jeff —— 李嘉丰（jiafeng4） | 数据 + VM + 批处理 + 仓库 | VM 访问、解码器、建簿、抽成 Parquet（第 0–3 层，`src/mdp3`、`src/pipeline`），让批处理一直跑，仓库卫生 |
| Yicheng Yang（yy85） | 数字独立核查 | 用原始报单手核几个簿 / 价差 / 成交量数字；审数据概况 |
| Winston —— 王梓（ziw5） | 金融审稿 | 审图和 report 的金融错误（相对 vs 绝对价差、时段定义、局限） |

协作规则（来自计划和课堂）：

- 一个共享仓库是唯一事实源；feature branch、PR 进 `main`。
- 12/1 计划把流动性时钟的范围冻结为 2–3 个合约（ES、CL、一个利率合约当 Bund 替身）。最终提交另外包括 CME 比特币、
  Yicheng Yang 的合约规模阶梯研究（`research/ladders/`）和研究门户（`research-portal/`）里的中美期货与期权对比，
  时间范围都是 2025 年 2–4 月。
- 报告里每个数字都来自仓库里的脚本，可重新生成。
- 先用 1 合约 × 1 天验证再放大；核数字的人不是产数字的人。
- CME 比特币和已采集的中国商品期货、期权属于最终项目（研究门户）；原始行情数据仍然绝不进仓库。
- 仓库、Discord 和 report 的工作语言是英文；`*.zh-CN.md` 是给中文读者的镜像。
- 组会录制；组长每次写纪要；每 3.5 天全组 check-in（周二晚和周末 checkpoint 发教授）。

# 会议纪要模板（每次组会复制一段）

- 日期 / 起止时间：
- 出席（几点进 / 几点出）：
- 各人上次之后完成了什么：
- 未来 3.5 天计划：
- 录屏链接：

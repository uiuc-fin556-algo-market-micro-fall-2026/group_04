# 决策记录（短 ADR——report 的 methods note 从这里长出来）

[English](decisions.md) | **简体中文**

| # | 决策 | 为什么 | 后果 / 待定 |
|---|---|---|---|
| D1 | **只录了 Feed A；簿只在 ChannelReset4 / BookReset `J` / SnapshotFullRefresh52 之后被信任；RptSeq 断裂 → 不可信直到下一次复位。每个指标旁边都报覆盖率。** | `dc3-glbx-a-` = Feed A（Databento 命名，`ab` 才是仲裁版）。没有 Feed B，丢包无法修复。 | 有些天覆盖率会掉，这是数据的事实不是 bug。A/B 版能降 ~50 倍——问教授有没有。 |
| D2 | **流动性 = 只算本体档位（MDEntryType 0/1）；隐含档 E/F 不算。** | 隐含量不能以那个价格直接成交。 | 在价差分析里作为局限提及。 |
| D3 | **"深度"指 MBP10 的 10 档以内；指标用 L1 和 L1–L5。** | 行情里没有第 11 档。 | report 里写明；从不声称"总深度"。 |
| D4 | **时段按本地现金市场时间：Tokyo 09:00–15:00、London 08:00–16:30、New York 09:30–16:00。图用芝加哥钟（Globex 自己的钟）。** | 样本跨美国（3/9）和英国/欧盟（3/30）两次夏令时切换，写死 UTC 小时会错三周。 | `session_name` 列是精确的；图里的色带只是视觉辅助。 |
| D5 | **范围冻结：ES、CL、一个国债合约当 Bund 替身；2025-02 → 04；描述性，不找 alpha。** | 12/1 期末周计划："做不完的不做"。 | CL、ZN 的 SecurityID 待确认；教授给的当日 secdef 是权威。 |
| D6 | **解码用 numba 内核 + 纯 Python 回退；偏移从 CME 官方模板 XML 推导（内嵌 v13，测试断言）。** | VM 没有 C/C++ 工具链，numba 不需要；12/1 手写偏移让第一版扫描器全错。 | 140 万包/秒，加通道过滤 520 万；瓶颈是解压。 |
| D7 | **管道产出永不进仓库：entries（`.npz`）和 buckets（`.parquet` + `.coverage.json`）放 `/student_work/<netid>/`；仓库负责重新生成它们。** | 红线 1、2。 | report 引用产生每张图的 commit / tag。 |
| D8 | **英文是工作语言；`*.zh-CN.md` 是镜像。** | 半个组和教授只读英文。 | 镜像滞后时在 PR 里声明。 |
| D9 | **红线靠机制不靠记忆：`.gitignore` + `scripts/check_no_data.py` + `.githooks/pre-commit` + CI。** | "FBI could show up at the door"，以及 12/1 "截图会骗人" 的教训。 | 每个 clone 开一次钩子：`git config core.hooksPath .githooks`。 |
| D10 | **RV 是报价 RV：桶内相邻有效事件 mid 的对数收益平方和开根，单位 bp。** | 有些合约亚洲时段成交稀疏，成交 RV 不稳。 | report 里如实写；需要时可从 `trades` 表加成交 RV。 |

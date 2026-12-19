# research/ladders — 合约规模阶梯上的价格发现

**简体中文** | [English](README.md)

这个文件夹是 Group 4 的研究线。它回答两个问题：同一标的、不同规模的 CME 合约里，谁先发现价格（E-mini 对 Micro、GC/QO/MGC/1OZ、BTC 对 MBT 等）？表面上的最小变动价位（tick）效应里，有多少只是用中间价测量造成的？

- [`REPORT.md`](REPORT.md) 是按课程报告格式写的总结。它是自动生成的：改 `REPORT.template.md`，然后运行 `paper/build/make_report.py`。
- [`paper/main.pdf`](paper/main.pdf) 是论文全文。
- 研究门户（`research-portal/`）的 F2 页面以交互方式展示这些结果。它的数据文件 `research-portal/portal/data/yicheng_study.json` 由 `paper/build/make_portal.py` 生成。

这条线和流动性时钟主线用同一批 pcap，但解码器是自己写的，所以可以用来独立核对共用的数字。它还覆盖了主线没做的合约：NG 和 COMEX 金属（GC/SI/HG），这些都在采集数据里。

## 目录

| 路径 | 内容 |
|---|---|
| `pipeline/src/` | C 程序：解码器 `mdp3x`、订单簿 `mdp3book`、配对/VECM 统计量 `pairlab`；另有早期阶段的 `evlab`、`mdp3q`、`mbostat` |
| `pipeline/analysis/` | Python，只用标准库：`pairrep.py`（VECM、IS/CS/ILS）、`paperstats.py`（回归、bootstrap、逐一剔除）、`pairs_build.py`（阶梯定义）、`clock.py`（第 2 阶段：按交易时段算的流动性时钟，可以用来核对主线的时钟图），以及其他早期阶段的脚本 |
| `pipeline/scripts/` | VM 上的批处理，按阶段分；`stage8.sh` 生成论文用的输入 |
| `pipeline/tests/` | 15 个测试脚本，用合成输入和独立的 Python 参考实现 |
| `paper/` | LaTeX 源文件、自动生成的表格和图、`results/`（只有汇总统计）、`sim/`（蒙特卡洛模拟） |

## 重新生成

```bash
bash research/ladders/pipeline/scripts/build.sh                     # 需要 cc 和 zstd
for t in research/ladders/pipeline/tests/test_*.py; do python3 "$t" || break; done
cd research/ladders/paper
python3 build/make_tables.py && python3 build/make_figures.py && python3 build/check_macros.py
python3 build/make_report.py
python3 build/make_portal.py                                        # 研究门户 F2 的数据
pdflatex main && bibtex main && pdflatex main && pdflatex main
```

生成 `paper/results/` 的 VM 任务在 `pipeline/scripts/stage7.sh` 和 `stage8.sh` 里。它们直接读原地的 pcap，输出写到 `/student_work/$USER/`。除了复制到 `paper/results/` 的汇总报告，它们写出的东西都不进仓库。

## 数据规则

和仓库其他部分一样（团队 AGENTS.md 的红线 1）：不放行情数据、pcap 或提取出的记录。`scripts/check_no_data.py` 的 `ALLOW` 里白名单了 4 个 `.tsv` 文件。每个文件都是汇总统计，每行对应一个阶梯-交易日或一个模拟设定，不含价格、报价、订单或行情时间戳。

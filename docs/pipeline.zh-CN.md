# CME Globex 数据管道（MDP 3.0 → 订单簿 → 5 分钟桶）

[English](pipeline.md) | **简体中文**

> 对象：`/db_pcaps/glbx_pcaps/YYYYMMDD/dc3-glbx-a-YYYYMMDDTHHMMSS.pcap.zst`（Feed A，7 条通道混在一个文件里）
> 代码：`src/mdp3/`（解码 / 建簿 / 指标 / 时段）+ `src/pipeline/`（命令行）。全部数字可由本文命令重新生成。

## 0. 30 秒理解

```
pcap.zst ──extract──▶ entries/*.npz   (只留目标 SecurityID 的 T46/T48/T4/T30/T52 行 + 通道级断包)
                  ──build──▶ buckets/*.parquet  (每个 UTC 5 分钟桶: 时间加权价差/深度/不平衡/RV/成交量 + 覆盖率 + 时段标签)
```

- **extract** 是 numba 内核：帧解析 + 字段抽取在一个循环里完成，只把目标合约的条目物化（本机实测 137 万包/秒，加 `--ports` 516 万包/秒）。一个文件一个进程，`run_all extract` 并行。
- **build** 是纯 Python 建簿：只看目标合约的条目，所以很快。簿状态跨文件延续，**从一个交易日复位（美中 17:00 = 22:00/23:00 UTC）开始按时间顺序喂**；`run_all build` 自动带上前一晚 21:00 UTC 之后的文件做热身。
- **信任规则**：簿只在 ① ChannelReset4 之后的首次全量重发 ② `J`(BookReset) 条目 ③ SnapshotFullRefresh52 之后被认为可信；RptSeq 断裂 → 标记不可信直到下一次复位。不可信区间不产指标，只报 **coverage**。

## 1. VM 上第一次配置（约 5 分钟，只需一次）

```bash
W=/student_work/jiafeng4
cd $W && git pull                      # 仓库已经 clone 的话（见 scripts/vm_setup.sh 第一次怎么做）
./venv/bin/pip install -q numba zstandard   # numba 自带 LLVM；zstandard 可选（没有就走 `zstd -dc` 子进程）
./venv/bin/python -c "from src.mdp3 import have_numba; print('numba', have_numba())"
./venv/bin/python -m pytest tests -q   # 全部测试，不需要任何数据文件
```

## 2. 第一小时：体检 + 试点 + 计时

```bash
cd $W/repo && V=$W/venv/bin/python && nproc

# 2.1 一个文件里有哪些通道、哪些模板（不解码合约，几秒）
$V -m src.pipeline.run_all inventory --root /db_pcaps/glbx_pcaps --date 20250203 --hour 1500
#   期望：channels 里 310/312/318/341/344/382 …（= UDP 端口 - 14000），templates 里 46 最多、47 次之、48/37/4/30 都有

# 2.2 用真解码器量一个文件（计时 + 条目数），先只看 ES 通道
time $V -m src.pipeline.extract_file /db_pcaps/glbx_pcaps/20250203/dc3-glbx-a-20250203T150000.pcap.zst \
     --out $W/entries --sid 5002 --ports 14310
#   输出 JSON：book 条目数、trade、gap、MB/s。gap>0 正常（只有 Feed A）；book=0 说明 sid 或端口不对

# 2.3 一个交易日从复位开始建簿（前一晚 21:00 UTC 起 + 当天 144 个文件）
$V -m src.pipeline.run_all extract --root /db_pcaps/glbx_pcaps --dates 20250202-20250203 --hour-from 2100 \
     --out $W/entries --sids 5002 --ports 14310 --workers $(( $(nproc) - 1 ))
$V -m src.pipeline.run_all build --root /db_pcaps/glbx_pcaps --entries $W/entries --dates 20250203 \
     --contracts ESH5:5002:0.25 --out $W/buckets
#   看 *.coverage.json：events / gaps / level_mismatch（应为 0）/ invalid_intervals（应只有复位前那段）
```

## 3. 全量

```bash
$V -m src.pipeline.run_all extract --root /db_pcaps/glbx_pcaps --dates 20250203-20250430 \
     --out $W/entries --sids 5002 <CL 的 sid> <ZN 的 sid> --ports 14310 14382 14344 --workers $(( $(nproc) - 1 ))
$V -m src.pipeline.run_all build --root /db_pcaps/glbx_pcaps --entries $W/entries --dates 20250203-20250430 \
     --contracts ESH5:5002:0.25 CLH5:<sid>:0.01 ZNH5:<sid>:0.015625 --out $W/buckets
```

吞吐账（按本机基准外推，VM 上以 2.2 的实测为准）：解压约 15 分钟/天/核（1.3 TB/天 @ 1.5 GB/s），numba 解析 4–16 分钟/天/核。89 天 × 16 核 ≈ 2–3 小时；先砍到 3 合约 × 4 周就只要半小时。

## 4. 合约表（怎么填 `--contracts SYMBOL:SECURITYID:TICK`）

| 合约 | 通道（端口） | 2025-02/03 月的 sid | tick | 备注 |
|---|---|---|---|---|
| ES E-mini S&P | 310 → 14310 | **5002**（2/19 价 6132.5 已验证） | 0.25 | 6 月（ESM5）：很可能是 **4916**（02-03 比 5002 高约 55 点，待确认）；42005347 是错的（不在 310 通道）；MES 613425 |
| CL WTI | **382 → 14382**（NYMEX 原油及成品油通道，在抓包里） | 待用 inventory + 价格指纹（2 月 ~71–76）确认 | 0.01 | 之前"CL 不在数据里"是误判 |
| ZN 10Y / ZF 5Y | 344 → 14344 | ZF 42002219（108.83，1/128 跳） | 1/64 / 1/128 | ZN 待确认 |
| NQ / YM / RTY / BTC | 318 → 14318 | NQ 42003617、YM 42011026 | 0.25 / 1.0 | RTY 在 318 的产品表里 |

sid 会被回收（2025 年的 42003617 现在是别的合约），**不要用当前 secdef 反查 2025 的合约**；正式映射表要向教授要随 pcap 附带的当日 secdef 文件。价格指纹 + Yahoo/CME 公开结算价可做交叉验证。

## 5. 已知局限（写进 report 的那段）

- 只有 Feed A：单 feed 丢包 → RptSeq 断裂 → 当天剩余时间簿不可信（coverage 会掉）。A/B 仲裁版能把断裂降 ~50 倍。
- MBP10：第 10 档以外的深度不可见，"depth" 都是 10 档内的；隐含档（E/F）已剔除，不计入 outright 深度。
- 时段按 Tokyo / London / New York 本地现金市场时间定义（`sessions.py`），自动处理 2025-03-09 / 03-30 两次夏令时切换。
- RV 用事件间 mid 的对数收益平方和，是"报价 RV"，和基于成交的 RV 不同。

## 6. 质量门（计划里的"plain sanity checks"怎么落）

| 检查 | 在哪 |
|---|---|
| 价差永不为负 | `metrics._valid_mask` 剔除 ask≤bid 的事件；`test_empty_side_spread_is_nan_not_negative` |
| 同一天重跑结果一致 | 全流程无随机数、无墙钟；`extract` 的 JSON/npz 字节级可比 |
| level_mismatch = 0 | `*.coverage.json`，>0 说明偏移或簿逻辑有问题 |
| 覆盖率不到 50% 的桶没有指标，也不进任何时段统计（成交量也一样） | `bucket_metrics`；`session_means` / `session_table` / 时钟曲线按 `coverage` 过滤（D21） |
| 成交量：开盘 > 午盘 | 在 Parquet 上：`df.groupby('session_name')['volume'].mean()` |
| 成交量对账 | T48 的 `volume` 按 UTC 日求和 vs CME 公开日成交量（同一合约） |

硬检查一条命令（桶文件出来之后）：

```bash
$V scripts/sanity_check.py --parquet $W/buckets/*.parquet                   # 范围、level_mismatch、开盘 vs 午盘、覆盖率
$V scripts/sanity_check.py --parquet $W/buckets/ESH5_20250203.parquet --compare /path/to/rerun.parquet   # 重跑一致性
```

## 7. 文件

| 文件 | 作用 |
|---|---|
| `src/mdp3/schema.py` | 从官方 templates XML 推导偏移（内嵌 v13 副本；测试断言两者一致） |
| `src/mdp3/extract.py` | numba 帧/字段抽取内核 + 流式读 pcap(.zst) + inventory |
| `src/mdp3/book.py` | MBP 建簿、RptSeq/MsgSeq 断裂、复位/快照恢复、coverage |
| `src/mdp3/metrics.py` | 5 分钟桶：时间加权 spread/depth/imbalance、RV、成交量 |
| `src/mdp3/sessions.py` | 时段标签（DST 安全）+ Globex 维护停盘标记 |
| `src/mdp3/synth.py` | 合成编码器（测试用，也是协议的最小参考实现） |
| `src/pipeline/*.py` | `extract_file` / `inventory` / `build_buckets` / `run_all` |

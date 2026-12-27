# T4 复核与重跑

[冻结方案](plan.json) · [T1 协议](../protocol.md) · [T2 环境](../README.md) · [T3 排名与来源](../t3/REPRODUCE.md)

## 1　用归档复算

本次核对从原始 310,579 条语料重建 405 份上下文，逐一比对 810 次提交。13 份重新生成的统计、图和索引文件与归档相符。另核对了 30 条串行复验记录。每个题号、方法和尝试编号的组合只计一次。

从仓库根目录运行。以下只用 Python 3.11 标准库，读本地文件，无需 Lean、模型、向量或完整语料。

~~~sh
python -B -X utf8 phase1/t4/verify.py
python -B -X utf8 -m phase1.t4.recount
python -B -X utf8 -m phase1.t4.cold
python -B -X utf8 -m unittest phase1.t4.test_t4 phase1.t4.test_analysis
~~~

- [verify.py](verify.py) 独立读取冻结题面、提交记录和 CSV。逐一重建候选文件摘要，检查八组分母、两次尝试、额外诊断、路线命中、四格表、同题净增益、精确检验和零分歧时的区间。它不导入实验运行器、T2 验收器或 T3 评分器。
- [recount.py](recount.py) 核对正式运行前的[配置版本](https://github.com/fancheng5840074-bit/ail-lab/commit/a874b5d0a5b26a9415ac55a2c621a2c713f5c3b3)、代码、排名、导入清单、脚本顺序、各阶段环境与提交摘要。它临时重建统计表与图，逐文件比较后清理。压缩文件比较解压内容。
- [cold.py](cold.py) 在没有 `--out` 时只核对额外复验记录与原提交的关系。对本次发布的归档还会核验[进程计时](results/timing.json)、预算边界及两份记录的摘要。归档复算能发现内容或计分不一致，不能替代重新执行 Lean。
- 可选的 `python -B -X utf8 -m phase1.t4.recount --corpus` 从原始 JSONL 再生成全部输入、随机匹配和删除替换。需要已核对的 [Mathlib 语料](../../baselines/sources.json)。若本地没有，在仓库根目录运行 `python -X utf8 baselines/fetch_corpus.py`，约 332 MB。无需下载任何模型。

## 2　从题号还原提交

例如检查 011 的稠密检索第 2 次尝试。省略 `--export` 可直接阅读首段日志。加 `--json` 可看到未送入的候选及原因。导出仅写入一个新文件，不覆盖已有文件。

~~~sh
python -B -X utf8 -m phase1.t4.case 011 P3 2 --export phase1/runs/011_P3_2.lean
python -B -X utf8 -m phase1.t4.case 027 P3_mask 1 --json
python -B -X utf8 -m phase1.t4.case 015 P3_drop 2 --json
~~~

在 `results/` 下以 `id + method` 关联实际输入，再加 `attempt` 关联提交和验收。`attempts.jsonl` 中另存 `run_id`、`seed` 与 `engine`。编号 1 和 2 分别指两套脚本，实际执行次序按题号和种子打散。

| 材料 | 可以查什么 |
|---|---|
| `contexts.jsonl.gz`、`signatures.jsonl.gz` | 排名池 `pool`、与它逐项对应的 `reasons`、真正送入的 `shown = theorem_args` 和名称长度。此版 signatures 只含名称、类别、语料行号和长度 |
| `attempts.jsonl`、`proofs.jsonl.gz` | 全部尝试、脚本原文与摘要。冻结题面仅保留一份，按 [T2 规则](../validator.py)填回证明即可还原全部提交字节 |
| `checks.jsonl`、`templates.jsonl` | 原始状态、退出码、候选摘要、秒数、首段诊断和模板记录。T2 去除本机路径，每条诊断最长 2,500 字符 |
| `validation.json`、`resources.json`、`timing.json` | 三段运行的环境、打包和计时，以及按阶段汇总的开销。最后一份记录来自本次外层进程计时，精度为秒。单次耗时之和包含并行重叠 |
| `summary.csv`、`per_task.csv`、`paired.csv` | 8 组统计、逐题覆盖与两次结果、同题配对和区间。`primary=1` 仅标记 P3 对 P0 |
| `funnel.csv`、`coverage.svg` | 原始、导入、可用、送入四个步骤。`count_only` 和 `characters_only` 为事后放松另一项限制的离线覆盖计算，未运行新证明 |
| `attribution.csv`、`sensitivity.csv` | 通过的证明与候选池、显示名单和类型闭包的交集，另列遮名和删引理前后差异。失败项的空白没有引用证据 |
| `categories.csv`、`failure_modes.csv`、`cold.jsonl` | 预设粗分类、第一条可见报错细分、另行串行复查。原始成绩只取 `checks.jsonl` |

## 3　完整 Lean 实验

先按 [T2 环境说明](../README.md#准备-lean-环境)固定工具链、Mathlib、依赖和 `AIL_MATHLIB`，以及第 1 节的原始 JSONL。脚本仅适用于本项目已审阅的本地输入。Lean 编译可执行代码，目录和语法过滤不能隔离不可信程序。

[导入清单](IMPORTS.md)与[开发对照](PROBES.md)可单独复跑。正式实验读取冻结的 30 组导入向量与预检摘要。以下 PowerShell 命令使用新的空目录，演示将预检、正式搜索和额外复验放在同一个六小时截止时间内。配置中的搜索脚本和种子已固定。若只想复算本次实验，请用第 1 节。

~~~powershell
$ErrorActionPreference = 'Stop'
$work = Join-Path (Get-Location).Path 'phase1/runs/t4-replica'
if (Test-Path -LiteralPath $work) { throw '请选择新的输出目录' }
New-Item -ItemType Directory -Path $work | Out-Null
$until = [DateTimeOffset]::UtcNow.AddHours(6).ToUnixTimeSeconds()
Set-Content -LiteralPath "$work/deadline.txt" -Encoding ascii -Value $until
python -B -X utf8 -m phase1.t4.preflight --scratch "$work/tmp" --out "$work/preflight.json"
if ($LASTEXITCODE) { throw '预检未通过' }
python -B -X utf8 -m phase1.t4.run all $work
if ($LASTEXITCODE) { throw '运行未完成，请保留断点并检查日志' }
python -B -X utf8 -m phase1.t4.details --source "$work/archive" --out "$work/archive"
if ($LASTEXITCODE) { throw '诊断表生成失败' }
python -B -X utf8 -m phase1.t4.recount --source "$work/archive" --corpus
if ($LASTEXITCODE) { throw '复算结果不一致' }
python -B -X utf8 -m phase1.t4.cold --source "$work/archive" --scratch "$work/tmp" --out "$work/archive/cold.jsonl" --deadline-file "$work/deadline.txt"
~~~

`run all` 依次执行核心比较与遮名、P6、删引理，再合并、一致性检查、计分。相同目录在预算内可从已完成的提交继续，不能替换已记录的失败。总截止时间约束正式运行的 Lean 子进程和单独复验，预检程序只有每个子进程的超时限制。若时间不足，不将部分结果当作整组成绩。正式搜索和额外复验结束后只需保留 `archive/` 和自己的预检记录。

**额外复验的边界**　[串行复查](cold.py)在观察到进程异常后加入。对被验收的提交和异常终止的候选逐份复验一次，使用同一冻结题面和同一个提交文件摘要。每次由 T2 从头编译模板和候选，不读取之前的编译产物。复验不修复脚本、不追加策略、不覆盖原始记录、不改变分数。不同机器可能出现不同的耗时或进程退出状态。

## 4　分离 T3 已付出的检索成本

以下 Python 片段用 NumPy 读取 T3 已归档逐查询计时，提取本次 50 个联合题面与 027 遮名查询。批量全库扫描、加载及建库成本见 [T3 报告](../t3/README.md)，没有给单题分摊。

~~~python
from phase1.t3 import report
from phase1.t4.inventory import problems
_, rows, masks, _, _, z = report.load_evidence(report.HERE / "results")
ids = {t["id"] for t in problems()}
indices = [j for j, r in enumerate(rows + masks)
           if r["id"] in ids and r["task"] == "MPR" and r["style"] == "joint"]
assert len(indices) == 51 and indices[-1] == len(rows)
print(report.resource_summary({k: v[indices] for k, v in z.items()}, 50))
~~~

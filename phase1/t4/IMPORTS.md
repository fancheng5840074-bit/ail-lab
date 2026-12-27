# T4 前置检查 · 检索结果在原题环境中是否存在

[T4 报告](README.md) · [冻结题面](../frozen/tasks.jsonl) · [T3 排名](../t3/results/ranks.jsonl.gz) · [五组汇总](results/audit/availability.csv) · [逐题记录](results/audit/imports.csv)

## 一项会影响证明实验的限制

50 题有 30 种导入组合，其中 21 题直接导入 Mathlib，29 题只导入指定模块。对每种组合，按 T2 的普通文件方式加载 `Init` 和原始导入。在 Lean 内核环境中逐个查找 [LeanSearch v2 的 310,579 个名称](../../baselines/sources.json)，保存每一行的查找状态，合计 9,317,370 次查找。只检查库中原有的全名，不编译检索返回的文本，不补导入，也不读取其他版本的答案。

| 检索方法 | 原题环境找到的位置 / 2,500 | 原始完整覆盖@50 | 只保留找到的名称后 | 引理组宏召回变化 |
|---|---:|---:|---:|---:|
| 签名 BM25 | 1,821 | 9/50 | 7/50 | 29.42% → 25.76% |
| 描述 BM25 | 1,873 | 8/50 | 5/50 | 26.74% → 24.79% |
| RRF | 1,871 | 8/50 | 5/50 | 31.94% → 27.99% |
| 稠密检索 | 1,988 | 11/50 | 9/50 | 37.21% → 33.54% |
| 稠密检索加重排 | 2,008 | 12/50 | 10/50 | 41.32% → 37.66% |

用每题联合题面的原始前 50 名做交集，不用第 51 名及以后补齐。按[原评估程序](../../baselines/upstream/premise_metrics.py)在原题集上重新计算标注指标。稠密检索中，缺少的 512 个位置含 511 个普通名称和 1 个特殊记号声明，均来自局部导入题。重复出现的名称按其所在题和位置分别计数。

### 两个可复核的例子

| 题号 | 原题导入后未找到的标注名称 | 影响 |
|---|---|---|
| 020 | `isEquivalent_choose` 和 `Real.tendsto_one_add_pow_exp_of_tendsto` | 两个引理组均丢失 |
| 039 | `Polynomial.Chebyshev.abs_eval_T_real_le_one` | 失去完整的替代路线 |

[额外的 Lean 检查](results/audit/spot.json)在各自原始导入下执行 `#check`。两题都能识别 `Nat.add_comm`，三个待查名称分别报未知标识符或常量。039 的过时导入警告与 T2 一致。

**解释边界**　按点号分割的全名经 Lean 查找，可能漏掉带特殊记号、引号或不同名称编码的声明。查到的名称仍可能有解析、可见范围、类型类实例和前提问题。查不到某条引理，也可能存在等价结果或另一条证明。上表衡量原题导入对标注覆盖的限制，不能据此给证明成功率设上界。

## 独立开发对照

[MathlibMPR 之外的开发题](dev.py)只导入 Init。目标为自然数等式 `n ^ (k + 2) = n ^ k * n ^ 2`。无附加信息和提供 `Nat.pow_add`、`Nat.add_comm` 两种输入均经 T2 编译、内核重放和公理检查。后者的证明项直接依赖 `Nat.pow_add`，该名称没有出现在原目标类型的依赖闭包中。同一题把右侧的 2 改成 3 后编译失败。这三项只验证流程，不进入 50 题的计分。

[提交内容](results/dev/jobs.jsonl) · [检查与追踪](results/dev/checks.jsonl) · [版本记录](results/dev/environment.json)

进一步的[集合网格与正弦倍角对照](PROBES.md)分别从 T3 排名和手工给定的知识出发，检查删除实际引用的引理后，相同策略是否还能通过。

## 复核

从项目根目录执行。第一条只需 Python 标准库，检查所有名称查找向量的摘要，并复算汇总表和逐题表。第二条还需要已有的完整 JSONL，可从原始语料重建名称到行号的映射。

~~~powershell
python -B -X utf8 -m unittest -v phase1.t4.test_t4
python -B -X utf8 -m phase1.t4.audit --source phase1/t4/results/audit --out phase1/runs/import-report --corpus
~~~

按 [T2 的说明](../README.md)准备固定的 Lean 与 Mathlib，在同一个 PowerShell 中从头执行以下步骤。运行时生成的名称文件、未压缩查找向量和 Lean 编译产物只在临时目录保留。

~~~powershell
$work = (Join-Path (Get-Location).Path 'phase1/runs/t4-local')
python -B -X utf8 -m phase1.t4.dev --scratch "$work/tmp" --out "$work/dev"
python -B -X utf8 -m phase1.t4.inventory --scratch "$work/tmp" --out "$work/audit" --jobs 3
python -B -X utf8 -m phase1.t4.audit --source "$work/audit" --out "$work/audit" --corpus
~~~

[Library.lean](Library.lean) 中 inventory 输出的每个字节对应一个语料行，0 表示没找到，1 表示其他常量，2 表示定理常量。部分在语料中归类为实例的命题在 Lean 中也是定理常量。按[导入记录](results/audit/inventory.json)顺序拼接并压缩。[行号表](results/audit/lookup.json.gz)只含复核所需子集。不同机器运行耗时不同，比较查找向量摘要及两张 CSV 即可。

# AIL Lab · 机器可验证数学知识的检索与应用

**应用者能否在不通读证明全文的情况下，找到一条数学结论，确认它适用于当前问题，并独立验证结果？**

AIL Lab 用可复跑的实验拆解这个问题。当前处于建立基线的第一阶段。研究计划覆盖知识表示、需求建模、Transformer 检索、证明组合和工程评估。

[研究框架与实施方案](研究框架与第一阶段实施方案.md) · [T1/T2 预检与验收](phase1/README.md) · [T3 神经检索](phase1/t3/README.md) · [T4 检索辅助证明](phase1/t4/README.md) · [公共基线](baselines/README.md) · [排程证书](CERTIFICATES.md) · [后续对照实验](baselines/ROADMAP.md)

## 从一个例子开始

两个相邻的短场次各值 1 分，一个占满同一时段的长场次值 3 分。想接纳最多场次，应选两个短场次。想最大化收益，应选长场次。一份正确的最优性证书，只能保证它所绑定的目标。原型用独立提供的任务规格验收检索出的方案。

在仓库根目录使用 Python 3.11。仅用标准库即可按已确认的目标求解，并独立验证已有的样例证书。

```sh
python -X utf8 demo.py --direct
python -X utf8 demo.py --check examples/home.proof.json
```

要比较文本检索方法，可在虚拟环境中安装依赖。仓库提供五个训练种子的模型权重。

```sh
python -m pip install -r requirements.txt
python -X utf8 demo.py
python -X utf8 demo.py --backend ridge
python -X utf8 demo.py examples/unknown.json --ask --topk 6
python -X utf8 reproduce.py --check-only
```

## 已有实验

| 实验 | 已获得的证据 | 可复查材料 |
|---|---|---|
| AIL/0.1 排程 | 两类任务、六种目标。1,200 个小实例与穷举一致。首批 48 个范围内问题上，小型 Transformer 的平均 Top-1 为 38.33%，字符岭回归为 81.25% | [知识卡](library.ail.json)、[实验约定](PROTOCOL.md)、[归档结果](results/summary.json) |
| Mathlib 检索 | 同一份 310,579 条声明的知识库上，单次稠密检索在 810 个问法中有 540 个在前十名命中。69 道联合题面的完整路线覆盖数为稠密 20、重排 21 | [词法基线](baselines/README.md)、[五组结果](phase1/t3/results/summary.csv)、[逐题差异](phase1/t3/results/mpr_detail.csv) |
| 检索辅助 Lean 证明 | 50 道 MathlibMPR-Prop 原题上，固定两套自动化脚本，无检索与稠密检索均通过 0 题。另有一个定向构造的开发例能追踪到检索引理的实际使用 | [实验报告](phase1/t4/README.md)、[同题配对](phase1/t4/results/paired.csv)、[失败案例](phase1/t4/failures.md) |
| 来源和应用验收 | 核对四组论文登记，复核有理线性规划和公开矩阵分解 | [来源](baselines/evidence/README.md)、[优化](baselines/optimization/README.md)、[矩阵](baselines/alpha/README.md) |

这些实验使用不同题目。检索覆盖不能说明已证明原题，Python 实例检查也不能替代 Lean 证明重放。

## 第一阶段进度

T1 已冻结 [MathlibMPR-Prop 的 50 道题](phase1/frozen/tasks.jsonl)、评分标签、工具链和评测协议。T2 在 Lean 4.28.0-rc1 上完成 **50/50 道原题模板预检**。[16 个开发对照](phase1/results/checks.jsonl)全部符合预期，真实题 003 的占位证明也被拒绝。详见[逐题预检](phase1/results/preflight.jsonl)和[验收范围](phase1/README.md)。

**T3 已完成。** 复用 LeanSearch v2 的语料、预计算向量、检索提示及评分函数，在本地 CPU 上用 Qwen3-Embedding-8B 量化版查询，再用 Qwen3-Reranker-0.6B 量化版对同一批候选重排。每种方法评估 1,084 条查询。

| 方法 | QR 共同集 nDCG@10 | QR 前十命中 | MPR 完整路线覆盖@50 | 其中 Prop 覆盖@50 |
|---|---:|---:|---:|---:|
| 签名 BM25 | 0.1843 | 190/810 | 15/69 | 9/50 |
| 描述 BM25 | 0.2007 | 238/810 | 13/69 | 8/50 |
| RRF 融合 | 0.1926 | 218/810 | 15/69 | 8/50 |
| 稠密检索 | **0.4955** | **540/810** | 20/69 | 11/50 |
| 稠密检索加轻量重排 | 0.3939 | 453/810 | 21/69 | 12/50 |

轻量重排让 QR 前十净减少 87 个命中。MPR 按联合题面计分，重排仅净增 1 道完整覆盖，配对差的 95% 区间包含零。**44/69 题的候选池里本就缺少完整标注路线**，即使把这 100 个候选重新排序也无法补齐。详见[实验报告与个案](phase1/t3/README.md)和[复算步骤](phase1/t3/REPRODUCE.md)。

### T4 · 检索到定理后，Lean 能多证明几题？

**本轮未观察到提升。** 无检索和稠密检索均为 0/50，净增益 0 个百分点。两组都没有成功案例，不能由此断言检索对更强的证明器也无效。每题每组执行相同的两次固定搜索，保留失败、超时和进程异常。没有调用在线模型，也没有为证明环节下载模型。

稠密检索前 50 名里有 11 题覆盖完整标注路线。按原题导入检查后剩 9 题，再限制为最多 16 条、共 768 个名称字符后剩 5 题。这 5 题共 10 次尝试都未通过。见[各步覆盖变化](phase1/t4/results/coverage.svg)、[原题导入检查](phase1/t4/IMPORTS.md)与[逐题结果](phase1/t4/results/per_task.csv)。

单独提供参考引理名的 P6 在 40 题上保留了完整标注路线，仍为 0/50。八组对照加遮名、等长替换共 810 次提交，含 29 次进程异常和 1 次超时。[原样串行复查](phase1/t4/results/cold.jsonl)时，29 份返回编译错误，1 份再次超时。完整数据见[T4 报告](phase1/t4/README.md)和[失败分析](phase1/t4/failures.md)。

**T4 开发案例。** [一个集合网格问题](phase1/t4/PROBES.md)复用了 T3 对自然语言 O5 的检索结果。固定 Lean 策略在稠密前 3 名下证明成功，直接使用第 2 名引理。空列表、重排前 3 名和等长替换第 2 名均失败。开发时已看过该排名，不能用这个案例估算 50 道原题的成功率。

下列命令只需 Python 3.11 标准库，可检查冻结数据、T2 验收记录、T3 检索主表和 T4 证明记录。最后一条查看 022 的候选及缺失的几何前提。[复核说明](phase1/t4/REPRODUCE.md)另列原始语料复算与 Lean 重跑。

```sh
python -X utf8 phase1/freeze.py --check
python -X utf8 -m unittest -v phase1.test_freeze phase1.test_validator
python -X utf8 phase1/audit_results.py
python -X utf8 phase1/t3/verify.py
python -B -X utf8 -m unittest phase1.t4.test_t4 phase1.t4.test_analysis
python -B -X utf8 phase1/t4/verify.py
python -B -X utf8 -m phase1.t4.recount
python -B -X utf8 -m phase1.t4.case 022 P3 1
```

## 复现公共检索

仓库包含逐题排名和评分数据。安装 NumPy 后，可在 `baselines` 目录直接运行 `python -X utf8 -m unittest -v test_baseline`。只在重新建索引或核对完整语料时，才需要恢复 332,091,886 字节的 Mathlib 快照。

```sh
cd baselines
python -X utf8 fetch_corpus.py
python -X utf8 retrieval_baseline.py
python -X utf8 diagnostics.py
```

下载脚本使用[固定版本与校验值](baselines/sources.json)，已有语料则只做本地核验。后两条命令会更新 `baselines/results/` 中同名结果。更多实验见[复现说明](baselines/README.md)。

## 第三方材料

- LeanSearch v2 的基准与评分文件保留[上游许可证](baselines/upstream/LICENSE)及[文件来源](baselines/sources.json)。
- AlphaEvolve 示例的数据署名、变换与许可见[矩阵核验说明](baselines/alpha/README.md)。
- Palomar 登记元数据、论文及代码的来源见[跨库核对说明](baselines/evidence/README.md)。

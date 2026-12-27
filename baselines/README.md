# AIL 数学知识复用基线 · 第一轮

目标是把“知道在哪找”“已有证明覆盖什么”“新任务能不能用”“算出的结果是否可靠”分开衡量。当前可复跑的是两项全语料检索评测、四组跨库来源核对与两类工程算例。它们使用不同题目。原型没有跑通从 Hexagon 输入到新算法部署的同题链条。

[后续基线与消融设计](ROADMAP.md) · [首轮实验约定](PLAN.md) · [上游版本清单](sources.json) · [逐条排名](results/ranks.jsonl) · [逐题判定](results/per_query.csv)

**T3 补充实验**　在下述同一库和同一批查询上，已增加[预训练稠密检索与轻量重排](../phase1/t3/README.md)。共同集 nDCG@10 分别为 0.4955 和 0.3939，联合题面完整覆盖@50 分别为 20/69 和 21/69。五种方法可从[同口径主表](../phase1/t3/results/summary.csv)与[配对区间](../phase1/t3/results/contrasts.csv)直接比较。以下保留首轮词法结果。

## 1　能否根据需求找到可用知识

使用 [LeanSearch v2](https://github.com/frenzymath/LeanSearch-v2) 的 [Mathlib v4.28.0-rc1 JSONL](https://huggingface.co/datasets/FrenzyMath/lsv2-mathlib-v4.28.0-rc1-jsonl) 全量语料与两份原始评分模块，候选集有 **310,579 条不同名称的声明**。同一份语料分别按 Lean 名称加签名、英文名称加描述建立 BM25 索引，第三组对前两组各前 100 名进行 RRF 融合。索引不读取标注答案，评分按全名匹配。参数在 PLAN.md。下表为本地 CPU 实测值。

| 表示 | QR 共同集 nDCG@10 | QR 共同集 R@10 | MPR 引理组 R@50 | MPR 完整路线覆盖@50 |
|---|---:|---:|---:|---:|
| Lean 名称与签名 | 0.1843 | 190/810 · 23.46% | 32.67% | 15/69 · 21.74% |
| 英文名称与描述 | 0.2007 | 238/810 · 29.38% | 28.31% | 13/69 · 18.84% |
| 两路排名融合 | 0.1926 | 218/810 · 26.91% | 35.83% | 15/69 · 21.74% |

- **MathlibQR** 共 946 个问法，标注 200 条声明，其中 theorem 或 lemma 共 75 条，其余含定义、结构、实例等。与论文的共同集一致，主表只用覆盖所有目标的 171 条声明对应 810 个问法，但搜索仍在整个库中进行。完整集有 11 个目标名称在该语料中不存在，保留计零。每问只有一个标注，R@10 表示前 10 名命中比例，nDCG@10 还会奖励更靠前的命中。
- **MathlibMPR** 69 题、204 个引理组。每组中任一可替代引理命中即算命中。R@50 是逐题引理组召回的宏平均。覆盖率要求找到某一条已标注路线的全部组。主表输入为自然语言加 Lean 题面，评分单位是问题。没有做 Lean 证明生成。纯自然语言的额外对照见 [mpr.csv](results/mpr.csv)。同名目标均不在固定候选快照中，每个引理组至少有一个候选存在。
- **不确定性**　共同集按声明聚类，MPR 按问题配对重抽样 5,000 次。英文描述相对签名的 nDCG@10 差值为 +0.0164，百分位区间约 [−0.0145, +0.0469]。融合相对签名的 MPR 覆盖差为 0 个百分点，区间约 [−5.80, +5.80]。主指标不足以判定哪种表示普遍占优。表内 CSV 比例用 0 至 1，[配对结果](results/paired.csv) 以差值乘 100 展示。
- **外部参考**　[LeanSearch v2 表 1–3](https://arxiv.org/html/2605.13137v1) 中神经重排的共同集 nDCG@10 为 0.623，R@10 为 78.0%。推理模式报告 MPR 完整覆盖@50 为 43.5%。这些是原作者结果，不是本轮复现。推理流程、索引和成本差异尚未控制，不能将分差归因于单个模块。

## 2　哪些题值得下一轮优先研究

以下是看过主结果后的诊断，适合产生下一轮假设。参见 [按问法分组](results/qr.csv) 与 [方法互补性](results/diagnostics.json)。

- 在全体 199 条自然语言问法上，英文描述 R@10 为 36.18%，Lean 签名为 17.59%。在 199 条偏 Lean 的问法上，签名为 41.21%，英文描述为 22.61%。初期 AIL 适合同时保留两类字段，并用未看过的命题族验证按输入选择字段是否有益。
- 810 条中，前 10 名仅签名命中 79 条，仅描述命中 127 条，两者都命中 111 条。知道答案后取两路成功并集可覆盖 317 条，但这使用了答案，且可能查看多达 20 条候选，不能当作可部署的 R@10。
- 联合题面检索时，相对签名基线，融合额外覆盖 mathlibmpr_053 和 063，却漏掉 018 和 078。完整覆盖数没有净增长。在 50 题 Prop 子集上，[T4 固定 Lean 证明实验](../phase1/t4/README.md)中签名 BM25、融合和稠密检索实际都完整覆盖同样 5 题，三组与无检索均通过 0 题。详见[覆盖分解](../phase1/t4/results/funnel.csv)及[配对结果](../phase1/t4/results/paired.csv)。
- 联合输入保留了题面中的定理名。027 和 036 的联合题面中直接出现标注引理全名。事后去掉两题，三组覆盖数仍为 15、13、15，分母降至 67。题面没有完全匿名化。此检查只检测字面出现，不排除其他语义提示。

## 3　能否核实来源和计算结果

| 环节 | 实际完成 | 还不能推出 |
|---|---|---|
| [Hexagon 与 Palomar](evidence/README.md) | 四组版本记录，六个中文试问。核对指定提交的四份 Challenge 文件 SHA-256 与登记值一致，涉及 26 个登记声明 | 未重放 Lean 证明，未验证中文问题和定理的完整语义对应。小样本没有检索准确率含义 |
| [CvxLean 与 Lean LP](optimization/README.md) | 检查根号变换条件和反例。有理 LP 最优值 36，删约束后最优值 42，该解在原模型不可行 | 运行的是独立 Python 算术检查，没有调用两个上游求解系统 |
| [AlphaEvolve](alpha/README.md) | 公开的 2×4 与 4×5 矩阵乘法分解，32 个乘积。1,600 个系数全部通过整数检查，改错一个系数后检测到 24 处不一致 | 没有重新发现算法、跑进化或测硬件加速。构造只给秩的上界 |

## 4　复现与添加模型

在本目录中使用 Python 3.11 和 NumPy。本轮版本为 Python 3.11.5、NumPy 1.24.3。仓库中保留了排名和评分数据。首次从源码重建检索索引前，运行 `python -X utf8 fetch_corpus.py` 从固定版本恢复 332,091,886 字节的 `data/mathlib.jsonl` 并校验 SHA-256。已有文件时仅在本地检查。语料就绪后可离线用 CPU 检索。所有工程检查只依赖标准库。重跑会刷新 results 下同名结果。

```powershell
python -X utf8 retrieval_baseline.py
python -X utf8 diagnostics.py
python -X utf8 -m unittest -v test_baseline
python -X utf8 evidence/check.py
python -X utf8 optimization/check_examples.py
python -X utf8 -m unittest discover -s optimization -v
python -X utf8 alpha/verify.py
```

仅重算指标运行 `python score.py`。外部检索器请使用 `python score.py new_ranks.jsonl results/new_model`，避免覆盖现有结果。文件每行一个 JSON 对象，每种方法应提交 QR 946 条及 MPR 的 69 × 2 条，失败填空列表，字段取值与 results/ranks.jsonl 一致。实际输入见 retrieval_baseline.py 的 queries()，仅将 text 交给检索器，严禁传入 gold。新排名最多含 100 条声明全名，MPR 可使用原仓库的文档 ID 格式。只在同一文件中列出 formal 对照与新方法时，脚本才计算配对差值。

```json
{"task":"QR","id":"O1","style":"q1c_natural","method":"new_model","retrieved":["Lattice"]}
```

T3 从语料核对出 12 个合法声明名本身含 `::`。QR 的[输入校验](score.py)按完整名称放行这些已核对的条目，继续拒绝文档编号。用旧排名重新生成的四份评分文件与已保存结果完全一致。在仓库根目录执行 `python -X utf8 -m phase1.t3.report --corpus` 可核对 12 个名称对应的原始行和神经检索归档。

上游 7 个原文件放在 upstream 中，遵守 [上游许可](upstream/LICENSE)。sources.json 提供内容散列、语料固定地址及 Git blob 标识。检索脚本使用官方指标函数，额外的 RRF、诊断、工程验算由本项目实现。检索成绩没有合并此前的六分类合成练习。

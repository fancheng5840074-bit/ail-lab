# AIL 公共基线与增量实验

**研究问题**　在同一批新任务上，固定求解器、证明器与总计算预算后，已验证的外部数学知识能否提升原始任务的成功率？若能，贡献来自更好的搜索、对假设的核对、证明组合，还是更强的代码优化？

这里保留三组彼此独立的研究证据。跨库记录解决来源追溯，公开检索任务解决排序评价，工程算例解决输出验收。各组题目不同，不能把各自的通过率相乘当作端到端效果。第一轮已有的本地测量见 README.md。

## 1　七项工作的复用边界

| 工作 | 现成产物及本地角色 | 如何继续对照 |
|---|---|---|
| [Hexagon](https://hexagonmath.org/api/v1) | 论文版本与作者对 AI 和人类角色的披露。已取四组关联样例 | 提交者对理解程度的声明只用于分层。逐项提取结论，正文断言与机器证据分开 |
| [Palomar](https://palomar-registry.org/llms.txt) | 已保存四份版本化记录，绑定源提交和 Challenge 摘要值 | 在隔离环境按[官方命令](https://github.com/PalomarRegistry/PalomarDatabaseTools#reproducing-an-entry)重放原证明，独立记录构建失败、未重放、检查失败。默认重放仅跑 Lean 内核 |
| [Lean](https://lean-lang.org/doc/reference/latest/ValidatingProofs/) | 已核对四份声明文件的哈希，使用 Lean 签名作检索文本 | 目标与答案分存，锁定工具链、定义、允许公理，用 [Comparator](https://github.com/leanprover/comparator) 对照原任务。题目模板可留证明空位，提交的证明不得依赖占位公理 |
| [LeanDojo-v2](https://github.com/lean-dojo/LeanDojo-v2) 与 [ReProver](https://github.com/lean-dojo/ReProver) | 规划为局部证明状态对照。两者有版本差异，不能假定接口兼容 | 先按原仓库的 random 与 novel_premises 划分复现单步召回。之后在同一快照导出可见引理与证明状态，仅在当前目标卡住时补查 |
| [LeanSearch v2](https://github.com/frenzymath/LeanSearch-v2) | 复用完整 JSONL、已发布的 8B 文档向量、两组标注、提示与原始评分函数。已完成 [T3 CPU 稠密检索与 0.6B 重排](../phase1/t3/README.md) | T4 保留单次稠密检索为 P3 主组。多轮规划、不同候选深度及论文的 8B 重排另列 |
| [CvxLean](https://github.com/verified-optimization/CvxLean) 与 [Lean LP](https://github.com/leanprover/lp) | 复用根号优化例与有理线性规划例，手工论证并用 Python 独立复核 | CvxLean 验模型变换，Lean LP 验有理线性规划的实例证书。前者的通用锥规划输出不能直接交给后者，只有能保持语义地映射为有理 LP 的子集才接通 |
| [AlphaEvolve](https://github.com/google-deepmind/alphaevolve) | 官方 32 项公开矩阵分解和独立整数验算 | 用固定维数、系数域和检查器，比较随机样例、无检索生成、同预算检索辅助生成。公开最小实现与 Google 内部生产版分列。此次只核验公开结果 |

来源和许可随每个子目录保留。不要把论文正文、外部代码、登记元数据的许可混为一谈。

## 2　值得加入的对照与数据

- **图增强强对照**。[LeanGraphSearch](https://github.com/PlusLabNLP/LeanGraphSearch/blob/main/REPRODUCING.md) 提供图扩展、预算跟踪和冻结证明空位的脚本。语义检索叠加依赖图已有公开实现，应与其直接比较。合计所有阶段的模型调用、检索、编译和失败成本。
- **跨语言与跨表示**。[BRIGHT 的 TheoremQA-Theorems](https://arxiv.org/html/2407.12883v3) 从问题检索 ProofWiki 中的数学内容，[TheoremQA](https://aclanthology.org/2023.emnlp-main.489/) 评价 STEM 答案。保留各自语料和原评分，不能把 ProofWiki 标识当 Lean 声明名。若加中文，将翻译及原题作为同组的配对子实验。
- **应用数学证明**。[CAM-Bench](https://github.com/optpku/CAM-Bench) 含 778 道练习、1,000 个待证目标，覆盖矩阵分析、凸优化等。题目有自然语言和 Lean，缺省没有 MathlibMPR 式参考引理组。可测原目标证明通过率，不能直接算引理召回。Lean v4.28.0 与检索快照 v4.28.0-rc1 分别记录，做交集与同名异义检查。
- **需求解释**。[NL4Opt](https://github.com/nl4opt/nl4opt-competition) 有数学表示和评测工具，[OptiMUS](https://proceedings.mlr.press/v235/ahmaditeshnizi24a.html) 可提供自动建模思路。先比较目标和约束是否表达正确，再独立验数值证书。约束漏项时，两套模型偶然给出相同最优值也不能判为语义等价。
- **算法实现与部署**。[AlphaTensor](https://github.com/google-deepmind/alphatensor/tree/main/algorithms) 可作已有分解库，[OpenEvolve](https://github.com/algorithmicsuperintelligence/openevolve) 可作搜索策略对照。[FloatLib](https://github.com/lean-dojo/FloatLib) 提供数值误差和带证明后端的参考。算法项数、浮点误差和真实硬件速度应分别测量。

## 3　首个跨环节实验

**2026-12-27 更新**　题面与评分标签、Lean 和 Mathlib 环境、验收器及独立对照见 [T1/T2 目录](../phase1/README.md)。[T4](../phase1/t4/README.md)按[冻结配置](../phase1/t4/plan.json)实现 P0、P1、三种 P2、两种 P3 与 P6。P3 以 T3 的单次稠密排名为主，重排单列。多轮检索、P4、P5 和 P7 尚未运行。

MathlibMPR-Prop 的 50 道原题上，无检索和稠密检索在本轮本地策略下均为 0/50。下一轮可先用独立开发题检验对局部前提和证明组合的支持，再冻结方法，在外部题集（如 FATE-H）上复核。已查看的 50 道题仍作为诊断集。

| 组 | 附加信息 | 要回答的问题 |
|---|---|---|
| P0 | 无检索 | 基础证明器能完成多少题 |
| P1 | 按声明类别和上下文长度匹配的随机候选 | 改善是否只是增加了上下文 |
| P2 | 本地 BM25 / RRF | 低成本词法检索能否带来收益 |
| P3 | LeanSearch v2 标准模式、推理模式分别测 | 语义排序和多步推理有多大贡献 |
| P4 | 同一后端加 LeanGraphSearch | 图扩展能否增加可核对的成功数 |
| P5 | 与 P4 使用相同总预算，按证明失败状态调 ReProver | 哪些题受益于局部补查 |
| P6 | 给出参考引理组，仅在有标注的题上跑 | 估计检索之外还有多少困难，不视为理论上限 |
| P7 | 在同一后端对比 AIL 字段与等长文本 | 控制模型规模、证明器和上下文长度后，单独测结构化表示增量 |

**主要终点**　固定原始目标、允许公理与依赖后，通过检查的题数除以全部题数。主要效应为同题通过率相对 P0 的百分点差，同时列出新增成功、退化、两者均过、两者均失败。缺证、超时和系统失败均保留在总分母，另列环境失败原因。

**知识是否真的被使用**　记录最终证明项直接引用了哪些检索声明，另列传递依赖。去掉特定候选后，按同等预算重跑。直接引用说明使用痕迹，消融可为因果判断增加证据，两者都不能证明某个引理逻辑上不可替代。避免把同一版本的目标原证或后续新增同名声明放入候选。

**预算和切分**　记录模型和版本、温度、随机种子、上下文长度、重排规模、生成 token、检索次数、编译次数、墙钟时间及每成功题成本。离线索引与在线成本分列。整题或同源声明为配对单位，种子不增加独立题数。开发集与最终报告集按来源、命题族、版本及改写关系隔离，若使用这批题调参则另设独立测试集。

## 4　最小 AIL 可以先是一张证据索引表

复用 [formalization.yaml](https://github.com/mathlib-initiative/formalization.yaml) 的来源描述、Palomar 的版本标识和 Lean 的形式签名。单项记录先保留 source_id、source_version、repo_commit、lean_toolchain、declaration、hypotheses、conclusion、verification_scope、checker、implementation、cost_evidence。无执行方法的定理可以支持证明推理，禁止据此声称已有可部署算法。

将登记重放、对新目标的桥接证明、结果证书、实际性能测量拆为四个独立字段，允许 unknown。对同文未覆盖的项只评价“所给证据是否支持该项”。真正要测试的 AIL 增量是应用前提、目标和可用证据分开表示后，误用是否减少，以及在相同正确率下是否能降低验证成本。

# 两个开发对照 · 怎样确认知识被用到了

[T4 正式实验](README.md) · [原题导入核对](IMPORTS.md) · [T3 检索实验](../t3/README.md) · [T2 验收器](../validator.py)

这里检验一个窄问题。只改变提供给同一自动化脚本的定理名称，能否让一份原本通不过的证明通过，并在 Lean 最终接受的证明项里找到相应依赖？这两道题由项目构造，均不属于 MathlibMPR-Prop 的 50 道题。**不能把 2 个正例当作统计证据，也不能用它们估计正式实验的通过率。**

## 真实排名的应用例子

[上游 MathlibQR](../../baselines/upstream/MathlibQR.json) 的 O5 自然语言问法询问极小极大不等式。取 [T3 已归档排名](../t3/results/ranks.jsonl.gz) 中 `QR / O5 / q1c_natural` 这一行。**先看到了排名与目标命中，再选取具体的集合命题。** 没有把集合题重新送入检索器。开发时刻意选了检索有效的例子，用于检查引用和删除流程。

把 12 个自然数集合排成 3 行 4 列。先对每行取交集，再对三行取并集，结果包含于先对每列取并集、再对四列取交集的结果。直观上，某个数如果属于一整行，它就会出现在每一列里。Lean 中 `w : Fin 3 → Fin 4 → Set ℕ`，集合上的上确界表示并集，下确界表示交集，偏序表示包含关系。

| 条件 | 给定名称 | 结果 |
|---|---|---|
| 无检索 | 空 | 编译未通过 |
| T3 单次稠密前 3 名 | `iSup₂_iInf₂_le_iInf₂_iSup₂`、`iSup_iInf_le_iInf_iSup`、`iInf_sup_iInf_le` | **原命题通过** |
| T3 重排前 3 名 | `iSup₂_iInf₂_le_iInf₂_iSup₂`、`le_iInf_iSup`、`sup_sInf_le_iInf_sup` | 编译未通过 |
| 删除稠密第 2 名并等长替换 | 保留第 1、3 名，替换为 `DirectedOn.sSup_inf_eq` | 编译未通过 |

[被接受的 Lean 文件](results/transfer/grid_dense_top3_1.lean)的证明项直接引用了 `iSup_iInf_le_iInf_iSup`。它在原稠密排名中为第 2，在重排中为第 10。对照使用第 3 名之后第一个同字符长度的名称，即第 38 名。换掉的声明始终存在于原始环境中。这个对照测量显式提示对一套有限策略的影响，无法证明相应数学定理不可替代。

[构造与提取代码](transfer.py) · [候选及实际提示](results/transfer/contexts.jsonl.gz) · [四次提交](results/transfer/proofs.jsonl.gz) · [四次编译、依赖与状态](results/transfer/checks.jsonl)

## 手工提供引理的对照

在另一道[正弦倍角题](results/probe/dev_shift_supplied_1.lean)中，给定 `Real.sin_two_mul` 后通过验收，证明项直接使用了该定理。无提示和把它换成相同字符长度的 `Real.cos_two_mul` 都未通过。[三组输入](results/probe/jobs.jsonl)和[验收记录](results/probe/checks.jsonl)完整保留。这里的提示来自手工选择。

## 什么保持不变

两个对照均导入同一版 Mathlib，每次只填入原题的证明空位。使用[同一脚本](proofs.py)依次尝试反身性、已有前提、[Lean 的反向搜索](https://lean-lang.org/doc/reference/latest/Tactic-Proofs/Tactic-Reference/#solve_by_elim)、化简、分情况处理及内置自动化。每个条件只有一次候选编译。验证按[原协议](../protocol.md)检查目标、依赖、Lean 内核重放与公理。额外记录证明项和目标类型的依赖闭包与候选池的交集。给脚本的输入只有名称，完整证明对所有条件都未提供。保留的 Mathlib 导入和已有自动化规则可以间接提供更多知识。

## 复验

两份通过的完整 Lean 文件已再次用 T2 单题入口独立编译并重放。正弦题用时 79.36 秒，集合题用时 80.14 秒。复验核对了原题、提交文件、类型、导入、直接依赖、公理和重放结果，均与归档一致。额外复验不增加尝试次数或成功数。

从项目根目录按 [T2 的说明](../README.md)设置工具链和 `AIL_MATHLIB`。前两条用独立的 T2 单题入口重新验证两份已接受的证明。后两条重新执行包含失败条件的开发对照。重跑采用新的临时目录。

~~~powershell
$work = (Join-Path (Get-Location).Path 'phase1/runs/t4-probes')
python -B -X utf8 -m phase1.t4.replay --group transfer --scratch "$work/tmp" --check-reviewed
python -B -X utf8 -m phase1.t4.replay --group probe --scratch "$work/tmp" --check-reviewed
python -B -X utf8 -m phase1.t4.transfer --scratch "$work/tmp" --out "$work/transfer"
python -B -X utf8 -m phase1.t4.dev --probe --scratch "$work/tmp" --out "$work/probe"
~~~

只复核归档时运行 `python -B -X utf8 -m unittest phase1.t4.test_t4`。这一步检查声明绑定和日志，无需模型、全库向量或 Lean。

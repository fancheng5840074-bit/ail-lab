# 第一阶段 · 从冻结任务到检索辅助 Lean 证明

[研究框架](../研究框架与第一阶段实施方案.md) · [T1 评测协议](protocol.md) · [T1 配置](config.json) · [环境锁](environment.json) · [验收摘要](results/summary.json) · [T3 检索](t3/README.md) · [T4 证明](t4/README.md)

## T4 检索有没有提高原题证明率

**固定的两套 Lean 自动化脚本未观察到增益。** P0 和稠密检索 P3 都是 0/50，配对差 0 个百分点。相同的 50 题还分别测了等长随机、三组词法、轻量重排和单独提供参考引理的诊断。每题每组两次编译机会，不调用在线模型。详见[正式主表](t4/results/summary.csv)、[每次检查](t4/results/checks.jsonl)、[失败分析](t4/failures.md)和[重跑步骤](t4/REPRODUCE.md)。

在根目录运行 `python -B -X utf8 -m phase1.t4.recount` 可离线复算。用 `python -B -X utf8 -m phase1.t4.case 022 P3 1` 可检查一个缺少二维条件的候选及其原始诊断。

在 30 种原始导入组合中用 Lean 查找全部语料名称。T3 稠密检索的 2,500 个前 50 名位置有 1,988 个查到，完整标注路线从 11 题降至 9 题。限制为可用定理、最多 16 条和 768 个名称字符后只剩 5 题。详见[逐题导入检查](t4/IMPORTS.md)和[各步覆盖变化](t4/results/coverage.svg)。独立开发对照均不计入正式 50 题。

[两个引理删除对照](t4/PROBES.md)进一步检验知识是否被使用。正弦题用手工指定的引理，集合网格题用 T3 自然语言排名。两例都能从提交文件追溯到直接引用，移除相关提示并替换成等长名称后，同一自动化策略均未通过。

## T3 检索进度

已在全库上完成单次稠密检索和同一批 100 个候选的轻量重排。联合题面下，50 道 Prop 题的引理组宏平均召回@50 分别为 37.21%、41.32%，完整覆盖分别为 11/50、12/50。两种方法在 10 题上都完整覆盖，重排新增 015 和 019，丢失 011。完整的 69 题、纯自然语言及遮名对照见[报告](t3/README.md)和[逐题明细](t3/results/mpr_detail.csv)。

T1 的协议和配置按原始字节保留。检索参数、预算和处理规则由 [T3 方案](t3/plan.json)补充。本地证明器、搜索次数和预算由 [T4 方案](t4/plan.json)固定。在仓库根目录运行 `python -X utf8 phase1/t3/verify.py` 即可独立复算检索主表，无需模型文件。以下记录保留 T1 与 T2 的验收范围。

## T1 与 T2 回答了什么

本轮检查两件事。第一，50 道 MathlibMPR-Prop 题能否按同一份快照逐题加载。第二，当有人提交一个证明时，验收器能否分辨证明正确、改变了问题、使用了未获准的公理以及环境故障。

**2026-12-25 的本地结果**

| 检查 | 记录 | 解读 |
|---|---|---|
| T1 数据冻结 | [50 题、50 个来源 PR](frozen/evaluation/manifest.json)，50 个不同的形式题面摘要 | 保留官方顺序，包括排在最后的 029。模型输入只有题号、自然语言和 Lean 题面 |
| 检索语料核对 | [310,579 条声明](frozen/evaluation/corpus_audit.json)，53 个目标全名均未命中。164 个引理组都有候选，273 个不同标注名中有 2 个缺失 | 核对范围是指定快照中的全名。缺失名称保留在标签中 |
| T2 公共题模板 | 50/50 模板编译并重放，未命中已导入的同名或相同类型目标 | 允许原模板含 `sorry`，逐题核对实际声明和依赖。详见[预检日志](results/preflight.jsonl) |
| T2 独立小题 | [16 项均符合预期](results/checks.jsonl)，含 1 个模板、2 份正确证明、13 个负例 | 用独立的自然数恒等式测试流程，未调用证明模型 |
| T2 真实题反例 | [003 题的 `by sorry` 被拒](results/negative_003.json) | 编译和重放成功，传递依赖中仍有 `sorryAx`，因此不能计为有效证明 |

**额外警告**　48 题仅提示声明仍使用 `sorry`。另两题单独重编译后确认，039 的 Chebyshev 导入和 064 的 ArithmeticFunction 导入各有一条过时提示，均返回 0。为保持与上游一致未改导入，详见[编译器原始提示](results/warnings.jsonl)。

**预检与解题分别计分。** 预检通过表示目标可以作为待证题使用。T2 没有尝试求解这 50 题，证明成功率由 T4 单独测量。

## T1 数据入口

- [tasks.jsonl](frozen/tasks.jsonl) 是唯一给检索或生成流程使用的题目文件。用 `id` 在程序内部关联记录，只把允许的题面字段送给模型。不要向模型挂载整个仓库。评分端持有[元数据](frozen/evaluation/metadata.jsonl)和[标签](frozen/evaluation/labels.jsonl)。
- [freeze.py](freeze.py) 先核对语料清单、题库和 ID 文件的摘要，再定位原题的唯一证明空位。记录原文、目标声明前缀、任务行摘要，区分 UTF-8 字节偏移与字符列号。源文本及空位后的 `end` 保留不动。提取规则只适用于这批固定模板。
- 上游名字用于和原标注对照，验收使用原题实际声明。三处差异如下。027 题中 `IsNonarchimedean` 出现在导入和前提两处。[遮名对照](t4/results/sensitivity.csv)只改检索输入。029 的局部定义、050 的两个局部类也随原题冻结。

| ID | 上游标注名 | 题面实际声明 |
|---|---|---|
| 003 | `DoubleCoset.finite_quotient_iff_exists_finset_iUnion_eq_univ` | `finite_quotient_iff_exists_finset_iUnion_eq_univ` |
| 043 | `integral_preimage` | `UnitAddTorus.integral_preimage` |
| 055 | `eq_of_zeroHypercover_target` | `CategoryTheory.eq_of_zeroHypercover_target` |

## T2 证明验收

1. [validator.py](validator.py) 核对原始输入、Git 提交、Lake 清单、工具链和依赖版本。只接受 `id`、`formal_sha256`、`proof` 三个字段。将一个经本地审阅的证明项放入已定位的空位，保留原前缀和后缀。输入须是简化的 Lean 项或 `by` 块，不接收整份源文件、外部编译产物或评分标签。
2. 分目录以相同模块名编译原题和提交。[Inspect.lean](Inspect.lean) 读取本次本地生成的两个 `Task.olean`，核对实际目标、宇宙参数、导入、Lean 解析并完成类型推断后的声明类型和模板的其他局部声明。目标相等使用 `Expr.equal`，保存的 `type_hash` 只供诊断。除同名检查外，也筛查已导入定理类型的 `Expr` 结构相等（`==` 忽略绑定变量名等差异）。命中会暂扣评分。此检查不穷尽数学等价。
3. 在原始导入环境中用 `Lean.Environment.replay` 重放本地声明，对验收目标递归收集公理。提交只允许 `propext`、`Classical.choice`、`Quot.sound` 的子集，额外本地公理即使未使用也拒绝。模板预检要求检测到原有 `sorryAx`。`direct_dependencies` 也包括类型与构造子，不能直接当作检索引理使用数。
4. 分类保存超时、模板编译错误、证明编译错误、环境故障、检查器异常和逻辑拒绝。对照按具体状态码匹配，不能用编译环境故障代替拒绝。运行记录包括[预检环境](results/preflight_environment.json)和[小题环境](results/controls_environment.json)，耗时有机器差异。

**信任范围**　只对本地已审阅输入进行实验。测试用的[变异源文件规则](fixtures/cases.json)仅供开发对照，故意绕过普通提交格式以直接验证底层类型和依赖比较。Lean 在编译期间可以执行代码，临时目录与语法过滤无法隔离不可信程序。验证信任官方工具链和对应预编译库，未从源代码逐项重证 Mathlib。后续接入任意外部生成代码时，需要单独隔离编译环境和访问权限。

## 复核和重跑

所有示例从仓库根目录执行。Python 3.11 标准库即可复查归档，下面三条命令无需网络、Lean、PyTorch 或 332 MB 语料。

```sh
python -X utf8 phase1/freeze.py --check
python -X utf8 -m unittest -v phase1.test_freeze phase1.test_validator
python -X utf8 phase1/audit_results.py
```

要独立核对完整候选库，先运行 `python -X utf8 baselines/fetch_corpus.py`，再运行 `python -X utf8 phase1/freeze.py --audit-corpus`。`--write` 会重新生成冻结数据，只在有意重建时使用。

### 准备 Lean 环境

本轮用 Windows 便携版 Lean 4.28.0-rc1、Python 3.11.5 和官方 Mathlib 缓存。需要把该版本真实的 `bin` 目录放在当前终端的 PATH 前部，或在已安装 elan 的终端中固定 `ELAN_TOOLCHAIN`。不要只依赖当前目录激活的工具链，验收器会在临时工作目录中调用 Lean。

已有本轮工作目录时，在 PowerShell 7 运行以下设置，将 `$tools` 改为本机工具目录。该目录下保留了 `lean-4.28.0-rc1-windows` 与 `mathlib` 两个子目录。

```powershell
$tools = 'E:\try\ail-lean-428rc1'
$env:PATH = "$tools\lean-4.28.0-rc1-windows\bin;" + $env:PATH
$env:AIL_MATHLIB = "$tools\mathlib"
$env:MATHLIB_CACHE_DIR = "$tools\cache"
lean --version
```

从空环境开始时，可使用安装了 elan 的 PowerShell 7，以下步骤会下载工具链和完整依赖，需要网络和数 GB 的可用空间。Mathlib 单独克隆到仓库外的空目录。已有上述便携环境时跳过这一段。

```powershell
$env:ELAN_TOOLCHAIN = (Get-Content phase1/lean-toolchain -Raw).Trim()
elan toolchain install $env:ELAN_TOOLCHAIN
$env:AIL_MATHLIB = Join-Path (Split-Path -Parent (Get-Location).Path) 'mathlib4-428rc1'
git -c core.autocrlf=false clone --depth 1 --branch v4.28.0-rc1 https://github.com/leanprover-community/mathlib4.git $env:AIL_MATHLIB
Push-Location -LiteralPath $env:AIL_MATHLIB
lake exe cache get
Pop-Location
```

仓库版本和 8 个依赖提交需要与 [environment.json](environment.json) 完全一致。若对 ProofWidgets 单独按提交浅克隆，还应取回对应的 `v0.0.86` 标签供 Lake 定位发布包，避免并行运行两个缓存构建。

### 重放开发对照及全部 50 题

本轮每个 Lean 子进程超时上限为 600 秒。全量预检用 4 个并发任务，每进程配置 2 个 Lean 线程。内存不足时可将 `--jobs` 调低。开发对照只依赖 Lean 本身，另外两项需要 Mathlib。新结果写入单独目录。

```powershell
$out = 'phase1/runs/local'
python -X utf8 phase1/validator.py controls --out $out
python -X utf8 phase1/validator.py preflight --out $out --jobs 4
python -X utf8 phase1/validator.py check --submission phase1/fixtures/negative_003.json > "$out/negative_003.json"
python -X utf8 phase1/audit_results.py --dir $out --write
```

第三条命令故意提交[占位反例](fixtures/negative_003.json)，预期退出码 1，须同时检查状态为 `forbidden_axiom` 并出现 `sorryAx`。最后一条核对所有记录并生成新摘要。若系统临时目录不适用，可为三条验收命令指定 `--scratch` 和一个可写的绝对路径。

`check` 对通过的单题证明返回 0，其余情况需查状态和错误信息。`preflight` 保留所有题号，遇到任何未通过项会返回非零。检查器与输入文件的摘要会进入归档，更新这些文件后请重跑整套对照，保留对应版本。

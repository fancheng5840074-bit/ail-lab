# T3 复算与复跑

从仓库根目录运行。若只为复核论文表格，直接执行第一节即可。下载与本地推理仅用于从向量重新生成排名。

## 1. 用归档复算

Python 3.11 标准库足以从原始标注与排名独立重算五种方法的逐题判定、30 行汇总和 60 个均值。

~~~powershell
python -B -X utf8 phase1/t3/verify.py
~~~

安装 NumPy 1.24.3 后可用项目原有的 [score.py](../../baselines/score.py) 重新计分。脚本在临时目录合并旧排名和 T3 排名，逐字节对比重算的表格。不会改写早期实验。以下命令都无需大模型、向量库、Lean 和 GPU。

~~~powershell
python -B -X utf8 -m unittest -v phase1.t3.test_inference phase1.t3.test_report
python -B -X utf8 -m phase1.t3.report
~~~

若已有完整 JSONL，追加 `--corpus` 核对每个候选序号对应的声明名，以及语料中全部含 `::` 的合法名称。追加 `--out phase1/runs/t3-rescore` 可另存新表。新环境用相同的 Python 和 NumPy 版本，跨版本浮点格式变化可能影响逐字节比较。

### 查看一道题

例如查看 T1 的 003 题，核对两种方法前五名。保存的是完整的前 100 名。下面的展示截断仅供检查，未给证明器提供任何信息。

~~~powershell
@'
import gzip, json
with gzip.open("phase1/t3/results/ranks.jsonl.gz", "rt", encoding="utf8") as f:
    for line in f:
        r = json.loads(line)
        if (r["id"], r["style"]) == ("mathlibmpr_003", "joint"):
            print(r["method"], *r["retrieved"][:5], sep="\n")
'@ | python -B -X utf8 -
~~~

## 2. 从固定模型重新计算

本轮在 Windows x64、Python 3.11.5、MinGW-w64 GCC 15.2.0 下运行。构建依赖 [llama.cpp b13712](https://github.com/ggml-org/llama.cpp/releases/tag/b13712) 的 Windows CPU 动态库。其他平台可直接复算归档，原生推理桥尚未做跨平台验证。所有路径均指向本次实验专用的工作目录。请在有足够空间的磁盘上运行，避免同时启动两个下载进程。

### 准备

~~~powershell
$work = Join-Path (Split-Path -Parent (Get-Location).Path) 'ail-t3-scratch'
$work = [IO.Path]::GetFullPath($work)
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:OPENBLAS_NUM_THREADS = '8'
$env:OMP_NUM_THREADS = '8'
python -m pip install --no-cache-dir numpy==1.24.3 psutil==5.9.8 tokenizers==0.21.4
python baselines/fetch_corpus.py
python -m phase1.t3.fetch $work metadata.pkl texts.pkl
python -m phase1.t3.corpus $work
~~~

建议在干净的虚拟环境中安装依赖。已有 Mathlib JSONL 时下载脚本只做校验。模型文件由 [清单](assets.json) 固定，下载器使用 Range 请求直接写入一个可续传文件，散列通过才改名。每次请求按整个分段的大小预记入账，重试也累计。若遇网络中断，重跑同一下载命令，保留分段文件和记录。不要删除传输账本后重复下载。

[语料检查](corpus.py) 先核对两个辅助文件的 SHA-256，拒绝加载外部对象，再分别验证每行原始记录和重建文本。只使用固定来源的已校验文件。成功后可移除这两个临时副本。下面的清理命令仅在相应步骤成功、且目录专供本次运行时执行。

~~~powershell
if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath "$work\corpus_check.json")) { throw 'Corpus check failed' }
Remove-Item -LiteralPath "$work\metadata.pkl", "$work\texts.pkl"
python -m phase1.t3.fetch $work llama-b13712-bin-win-cpu-x64.zip qwen3-reranker-0.6b-q8_0.gguf cuvs_index.bin Qwen3-Embedding-8B-Q8_0.gguf
python -m phase1.t3.build $work --download-headers
if ($LASTEXITCODE -ne 0) { throw 'CPU build failed' }
Remove-Item -LiteralPath "$work\llama-b13712-bin-win-cpu-x64.zip"
python -m phase1.t3.prepare $work
~~~

[构建程序](build.py) 另行读取与发行包同一提交的 7 个头文件并校验。准备程序从 [queries()](../../baselines/retrieval_baseline.py) 导出纯文本数组，校验 T1 原题、标注任务顺序及同名目标缺席。运行程序不读取评测数据文件，推理输入只含检索提示、题面及库内候选。准备和评分在推理进程外进行。各文件仍在同一机器上，这种分离不构成操作系统的访问隔离。

### 分词与开发检查

以下两份参考分词表仅供独立复查。推理桥本身使用 GGUF 内嵌的分词表。[token_check.py](token_check.py) 逐项比较编号与截断，文件校验值也在该脚本中。

~~~powershell
curl.exe -fLsS -o "$work\embedding-tokenizer.json" https://huggingface.co/Qwen/Qwen3-Embedding-8B/resolve/1d8ad4ca9b3dd8059ad90a75d4983776a23d44af/tokenizer.json
curl.exe -fLsS -o "$work\rank-tokenizer.json" https://huggingface.co/Qwen/Qwen3-Reranker-0.6B/resolve/e61197ed45024b0ed8a2d74b80b4d909f1255473/tokenizer.json
$cores = @(0,2,4,6,8,10,12,14)
python -m phase1.t3.dev $work rank --cores $cores
python -m phase1.t3.token_check $work dev
python -m phase1.t3.dev $work embedding --cores $cores
python -m phase1.t3.token_check $work embedding
~~~

此处的处理器编号适用于本次 i7-13700 的 8 个性能核。在其他机器上按本机拓扑替换，或省去 `--cores $cores`。开发检查使用库的前 100 条，名称与 QR 目标、MPR 参考引理及目标没有重合。检索前对 8 条库内文本重新编码并比对原向量。超长对照检查末尾标记保留。各检查通过后再继续。

### 推理与清理

~~~powershell
python -u -m phase1.t3.run $work encode --cores $cores
if ($LASTEXITCODE -ne 0) { throw 'Query encoding failed' }
Remove-Item -LiteralPath "$work\Qwen3-Embedding-8B-Q8_0.gguf", "$work\embedding-tokenizer.json"
python -u -m phase1.t3.run $work search --cores $cores
if ($LASTEXITCODE -ne 0) { throw 'Exhaustive search failed' }
python -m phase1.t3.check_pool $work
if ($LASTEXITCODE -ne 0) { throw 'Candidate verification failed' }
Remove-Item -LiteralPath "$work\cuvs_index.bin", "$work\queries.npy"
python -u -m phase1.t3.token_check $work rank
if ($LASTEXITCODE -ne 0) { throw 'Tokenizer mismatch' }
python -u -m phase1.t3.run $work rerank --cores $cores
if ($LASTEXITCODE -ne 0) { throw 'Reranking failed' }
python -u -m phase1.t3.check_rerank $work --cores $cores
~~~

首次推理会在工作目录记下 20 小时的整机墙钟截止时间。可在 `encode` 命令附加 `--until` 和含时区的 ISO 8601 时间，将准备阶段也包含在硬截止时间内。相同输入和配置可在原目录续跑未完成的编码或重排。超时、中断或文件不完整时，保留现有记录，禁止把半轮实验当作完整成绩。若需以空排名计某次失败，必须明确记录原因并另行生成含失败项的计分输入，不能跳过题目或填入另一方法的结果。

最后的 `check_rerank` 是独立的运行检查。复用全库检索预先抽查的 5 个行号，关闭前缀复用，逐对重算 500 个概率和排名。单独记录耗时，不修改正式候选或分数。

### 打包与核验

下面的输出目录应与已发布归档分开。确认大文件不再需要后清理工作目录内的重排模型、分词表、运行库和已归档的中间结果。保留项目原有的 Mathlib JSONL 即可供词法基线复用。

~~~powershell
$out = 'phase1/runs/t3-replay'
python -m phase1.t3.archive $work $out
python -m phase1.t3.report --dir $out --out $out --corpus
python -m phase1.t3.report --dir $out --corpus
python phase1/t3/verify.py --dir $out
~~~

跨机器重跑时，硬件、量化计算和浮点库可能影响接近同分的排名，耗时也会变化。检查新归档内部一致性，再对比两份汇总表。

## 3. 文件与计量口径

| 文件 | 如何读取 |
|---|---|
| [plan.json](plan.json)、[assets.json](assets.json) | 实验参数、修订、预算、掩码及文件散列。早期 T1 的配置保持冻结，T3 以此处的配置为准 |
| [ranks.jsonl.gz](results/ranks.jsonl.gz) | 每个查询两条记录，先稠密后重排。每条都有 task、id、style、method 和声明全名列表 |
| [masked.jsonl.gz](results/masked.jsonl.gz) | 027、036 的两组敏感性排名。只替换检索输入中指定字串 |
| [trace.npz](results/trace.npz) | 主查询按原顺序，末尾追加 027、036。row 使用从 0 开始的 JSONL 行号。cosine、r_yes、r_lengths、r_cuts 全都按稠密排名对齐。后两列分别是实际输入长度和截去的词元数 |
| [run.json](results/run.json) | 语料对应、开发检查、分词核验、各步开始和结束时间、运行环境、工作集峰值、散列和大文件下载账本。阶段耗时包含加载和校验 |
| [resources.json](results/resources.json) | 逐题在线编码、重排耗时的统计量和词元数。重排时间含分词及共用前缀计算。全库分块搜索按整批计时，不能用摊销值推断单次在线响应延迟 |
| [summary.csv](results/summary.csv)、[contrasts.csv](results/contrasts.csv) | 每组主次指标、配对差及 95% 区间。数值为原单位，覆盖差乘 100 才是百分点。相同切片的比较共享一套重采样索引 |
| [effects.svg](results/effects.svg) | 从 contrasts.csv 的两个主指标生成的配对差值图。图中 QR 用 nDCG 原单位，MPR 用百分点 |
| [pools.csv](results/pools.csv) | absent 表示池内不满足标注，below 表示池内满足但两种方法都未排入评价窗口。both、gained、lost 分别表示两者都命中、重排新增、重排丢失 |
| [qr.csv](results/qr.csv)、[mpr.csv](results/mpr.csv)、[per_query.csv](results/per_query.csv)、[paired.csv](results/paired.csv) | 原评分器直接产物。最后一张表的差值已乘 100，沿用按方法依次推进随机数流的原口径，抽样区间与共享抽样表可能有微小差异 |
| [mpr_detail.csv](results/mpr_detail.csv)、[sensitivity.csv](results/sensitivity.csv) | 各题的覆盖、召回、Prop 成员身份与遮名对照。pool 表示前 100 名内是否具备完整标注路线 |

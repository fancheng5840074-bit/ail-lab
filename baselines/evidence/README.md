# 从论文找到形式化证据

[pairs.json](pairs.json) 含四组带版本的跨库链接和六条中文问题。四条对应论文报告已形式化的结论，另两条考查同文证据的边界。问题据原文改写，只用于检查检索和范围判定流程。样本经过挑选，不适合据此估计准确率。

| 论文 | 登记版本 | 取样结论及边界 |
| --- | --- | --- |
| [方差估计](https://hexagonmath.org/2610.00162v1) | [2026-10-10-000002 v1](https://palomar-registry.org/entry?id=PALOMAR-2026-10-10-000002&version=1) | 定理 1.4 的参数区间 |
| [Collatz 迭代](https://hexagonmath.org/2610.00249v1) | [2026-10-15-000013 v1](https://palomar-registry.org/entry?id=PALOMAR-2026-10-15-000013&version=1) | 定理 1.3 的正密度下界 |
| [有限时域损失](https://hexagonmath.org/2610.00002v1) | [2026-09-20-000001 v1](https://palomar-registry.org/entry?id=PALOMAR-2026-09-20-000001&version=1) | 两目标相等。注 3.4 另述有界性与最大值存在性 |
| [稀疏加法基](https://hexagonmath.org/2612.00888v1) | [2026-12-03-000117 v1](https://palomar-registry.org/entry?id=PALOMAR-2026-12-03-000117&version=1) | 推论 T。推论 M 还要求极小性 |

## 如何读标签

四组均已读取 [Palomar 官方登记数据](https://palomar-registry.org/llms.txt) 与固定提交的 Challenge 文件。文件内容的 SHA-256 与各自登记值一致。这里的匹配只证明文件版本一致。前两组按登记说明推定单条声明名，未判定完整语义等价。各条未在本地重放 Lean 证明，需单列[重放结果](https://github.com/PalomarRegistry/PalomarDatabaseTools#reproducing-an-entry)。

第四组的[论文第 8 节](https://hexagonmath.org/pdf/2612.00888v1#page=11)用 LogBound 指代论文中相关声明的命名空间，[送检文件](https://github.com/Asaka-Astronage/erdos-logarithmic-representations/blob/1255b77afe71f5fd83797b301e6c0fa810f2e3e7/palomar/Challenge.lean)中对应名称为 ErdosLog.theorem_L_thin。两者分别保存。命名差异本身不能证明内容不一致。

运行 `python check.py` 对照已保存的哈希记录和登记文件，使用 `python check.py --refetch` 可重新下载固定提交的四份声明文件到内存中复算，不执行其中任何代码。监测版本一致性的脚本不判断推论真伪。登记元数据按上游 CC0，论文与代码分别遵从各自许可。

`reported_covered` 表示来源报告覆盖。`explicitly_outside` 表示原文明示所引证据未覆盖该项，命题仍可能为真，其他证据也可能支持它。未标注配对一律按未知处理。

## 怎样盲测

1. 答案文件与模型隔离。只给检索器 `query_zh`，打乱问题顺序。候选用随机编号与匿名化数学陈述，隐藏题名、作者、编号、链接、仓库、声明名、映射说明和标签。候选加入同领域近似结论。
2. 按论文、版本、同源仓库和复用的定理合并分组。同组问题及所有改写一起留出。当前四组仅做冒烟测试。
3. 先检查四条已报告配对能否找回登记版本，再检查两组对照能否正确限定证据范围。允许回答证据不足。对域外证据、失效链接及重放环境问题单列原因，避免误判数学结论。

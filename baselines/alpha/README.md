# AlphaEvolve 公开矩阵分解的独立核验

在本目录执行 `python -I -B verify.py` 即可离线复核。程序只使用 Python 3 标准库，向标准输出写 JSON。原例通过且阴性对照被拒绝时退出码为 0。[result.json](result.json) 保存了本次运行结果。

## 核验范围

[Google DeepMind 的官方标准秩笔记本](https://github.com/google-deepmind/alphaevolve/blob/main/matmul_tensor_decompositions/verification_rank.ipynb) 给出 `decomposition_245`，用 32 个双线性乘积表示 2×4 与 4×5 矩阵相乘。三个因子矩阵的形状分别为 8×32、20×32、10×32。按原约定，第三个矩阵对应 (AB)ᵀ 的行优先顺序。

[数据文件](decomposition_245.json) 从笔记本单元 `LICVJaCBeJ2C` 的三个数组字面量提取，原文件 Git blob 为 `aede9fc1d9a0d0446168fd27ade9cbcc90eeae94`。将每个半整数乘 2 写成整数，并统一正负零。提取过程没有执行笔记本代码。

[核验程序](verify.py) 用 Python 无限精度整数求三个因子对应项乘积之和。对每个输出 (AB)[ℓ,k]，逐一核对 A[i,j]B[s,t] 的系数。若 i = ℓ、j = s、t = k 同时成立，缩放后系数应为 8，否则应为 0。8×20×10 共 1600 个系数覆盖整个双线性映射。

原例的 1600 个系数均相符。阴性对照只在内存中把 U[0][0] 的原始值从 0 改为 1/2，发现 24 处不符。首个零基索引为 [0, 0, 3]，放大后的预期值为 0，实得 −2。结果给出秩的上界 32。实验未检验最小秩、硬件速度、有限精度误差或搜索效率。

## 来源与许可

原始材料署名为 Copyright 2026 Google DeepMind Technologies Limited。按照原笔记本首个单元，原软件遵循 [Apache License 2.0](LICENSE)，其他材料含此处转录并缩放的数值数据遵循 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode)。本目录独立编写的 `verify.py` 也采用 Apache License 2.0。项目论文见 [Novikov 等，AlphaEvolve: A coding agent for scientific and algorithmic discovery](https://arxiv.org/abs/2506.13131)。

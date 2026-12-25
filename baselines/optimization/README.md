# 两个优化实例的独立算术复核

从固定版本的上游 README 手工录入两个问题。下述推导和负例由本实验补充。仅执行 Python 标准库代码，未运行 Lean、CvxLean、LP、MOSEK 或 SoPlex。这里核对的是变换条件和实例证书，不能据此评价上游软件性能。

在本目录用 Python 3.11 执行以下命令，第一条重建 [results.json](results.json)，第二条独立枚举线性规划的边界交点并检查正负例。

```sh
python -B check_examples.py
python -B -m unittest -v test_examples
```

## CvxLean 的根号目标

[原题](https://github.com/verified-optimization/CvxLean/blob/c62c2f292c6420f31a12e738ebebdfed50f6f840/README.md#L63-L74) 在 y = 2x − 3、x² ≤ 2、x − y ≥ 0 下最大化 √(x − y)。令 t = x − y = 3 − x。因 x ≤ √2 < 3，前两个约束已保证 t > 0。即使省略第三个约束，原题的可行集也不变。

根号在非负区间严格递增，最大化 √t 与最大化 t 具有相同最优解，最优值需开方还原。等价的一维问题为在 [−√2, √2] 上最小化 x。取左端点得 x = −√2、y = −3 − 2√2，原目标最大值为 √(3 + √2)。程序用数对 [a,b] 表示 a + b√2，检查端点代入和非负条件。单调性及全区间论证在本段给出。

**改造反例**保留 x² ≤ 2，改成 y = 2x + 3 并省去 t ≥ 0。此时 t = −3 − x < 0。[该版本 mathlib 的 Real.sqrt](https://github.com/leanprover-community/mathlib4/blob/efad919b6687484ee26ac7c65a29c972d2112b8d/Mathlib/Data/Real/Sqrt.lean#L158-L202) 在负数上取 0，所以每个可行点都最优。取 x 为 0 和 −1，根号目标均为 0，改为最大化 t 后两个值却为 −3 和 −2，前者不再最优。若保留 t ≥ 0，改造题无可行点。

## leanprover/lp 的有理线性规划

[原题](https://github.com/leanprover/lp/blob/85eb9df5a37ac6d8e5f9c4ff92cdf65da3fc550e/README.md#L28-L30) 在 x₀、x₁ ≥ 0 及三行约束 x₀ ≤ 4、2x₁ ≤ 12、3x₀ + 2x₁ ≤ 18 下最大化 3x₀ + 5x₁。按顺序取非负乘子 (0, 3/2, 1)，加权相加即得目标上界 36。可行点 (2,6) 达到该界。

| 检查 | 目标值 | 判定 |
| --- | ---: | --- |
| 完整约束下的 (2,6) | 36 | 接受 |
| 完整约束下的 (2,5) | 31 | 可行，距上界 5，拒绝 |
| 删去第三行后的 (4,6) | 42 | 乘子 (3, 5/2) 证明改造题最优 |
| 将 (4,6) 代回完整约束 | 42 | 第三行左侧为 24，拒绝 |

验收器以有理数检查原始可行性、乘子 λ ≥ 0、Aᵀλ ≥ c 和目标相等。对任一可行点 z，均有 cᵀz ≤ λᵀAz ≤ λᵀb，故达到上界即可认证最优。删除约束的实验说明，正确证书只能保证所提交模型的结果。

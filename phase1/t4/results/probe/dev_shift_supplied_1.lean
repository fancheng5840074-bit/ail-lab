import Mathlib

namespace T4Dev

theorem shifted (x : ℝ) :
    Real.sin (2 * (x ^ 2 + 1)) =
      2 * Real.sin (x ^ 2 + 1) * Real.cos (x ^ 2 + 1) := (
  by
    classical
    first
    | (rfl)
    | (assumption)
    | (solve_by_elim (maxDepth := 3) (symm := false) [_root_.Real.sin_two_mul])
    | (simp_all [_root_.Real.sin_two_mul] <;> done)
    | (intros; solve_by_elim (maxDepth := 4) [_root_.Real.sin_two_mul])
    | (constructor <;> intros <;> solve_by_elim (maxDepth := 3) [_root_.Real.sin_two_mul])
    | (simp_all <;> done)
    | (grind)
)

end T4Dev

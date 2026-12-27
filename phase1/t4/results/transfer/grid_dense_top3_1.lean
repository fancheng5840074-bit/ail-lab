import Mathlib

namespace T4Dev

theorem grid (w : Fin 3 → Fin 4 → Set ℕ) :
    (⨆ i, ⨅ j, w i j) ≤ ⨅ j, ⨆ i, w i j := (
  by
    classical
    first
    | (rfl)
    | (assumption)
    | (solve_by_elim (maxDepth := 3) (symm := false) [_root_.iSup₂_iInf₂_le_iInf₂_iSup₂, _root_.iSup_iInf_le_iInf_iSup, _root_.iInf_sup_iInf_le])
    | (simp_all [_root_.iSup₂_iInf₂_le_iInf₂_iSup₂, _root_.iSup_iInf_le_iInf_iSup, _root_.iInf_sup_iInf_le] <;> done)
    | (intros; solve_by_elim (maxDepth := 4) [_root_.iSup₂_iInf₂_le_iInf₂_iSup₂, _root_.iSup_iInf_le_iInf_iSup, _root_.iInf_sup_iInf_le])
    | (constructor <;> intros <;> solve_by_elim (maxDepth := 3) [_root_.iSup₂_iInf₂_le_iInf₂_iSup₂, _root_.iSup_iInf_le_iInf_iSup, _root_.iInf_sup_iInf_le])
    | (simp_all <;> done)
    | (grind)
)

end T4Dev

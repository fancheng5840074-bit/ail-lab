import Lean
import Lean.Replay
import Lean.Util.CollectAxioms
import Lean.Util.Sorry

/-!
Inspect ordinary (non-`module`) Task.olean files compiled locally from a frozen
template and a proof-only substitution. Never accept an uploaded binary here.
Only the template's dependencies are imported. Replaying local constants does
not recheck the imported libraries or isolate execution of the compiler.
-/

open Lean

namespace AIL

structure Report where
  status : String
  target : String
  detail : String := ""
  imports : Array String := #[]
  related_declarations : Array String := #[]
  type_hash : String := ""
  direct_dependencies : Array String := #[]
  axioms : Array String := #[]
  local_axioms : Array String := #[]
  imported_target : Bool := false
  matching_imported_types : Array String := #[]
  replayed : Bool := false
  deriving ToJson

private def names (xs : Array Name) : Array String :=
  (xs.qsort Name.lt).map fun n => toString n

private def theoremAt (m : ModuleData) (n : Name) : Option TheoremVal := do
  let .thmInfo th ← m.constants.find? (fun c => c.name == n) | none
  return th

-- Expr.equal includes binder names and annotations. The hash reported below
-- is diagnostic only and is never used to decide equality.
private def sameLocal (a b : ConstantInfo) : Bool :=
  a.name == b.name && a.levelParams == b.levelParams && Expr.equal a.type b.type &&
  match a, b with
  | .defnInfo x, .defnInfo y => x == y && Expr.equal x.value y.value
  | .thmInfo x, .thmInfo y => x == y && Expr.equal x.value y.value
  | .opaqueInfo x, .opaqueInfo y => x == y && Expr.equal x.value y.value
  | .ctorInfo x, .ctorInfo y => x == y
  | .recInfo x, .recInfo y => x == y
  | .inductInfo x, .inductInfo y =>
    x.numParams == y.numParams && x.numIndices == y.numIndices && x.all == y.all &&
    x.ctors == y.ctors && x.numNested == y.numNested && x.isRec == y.isRec &&
    x.isUnsafe == y.isUnsafe && x.isReflexive == y.isReflexive
  | _, _ => false

private def isAxiom : ConstantInfo → Bool
  | .axiomInfo _ => true
  | _ => false

private def permitted (n : Name) : Bool :=
  n == `propext || n == `Quot.sound || n == `Classical.choice

private def inspectFiles (target : String) (original : String) (solution : Option String) :
    IO Report := do
  let n := target.toName
  let (ref, _) ← readModuleData ⟨original⟩
  let report : Report := {
    status := "invalid_template"
    target := target
    imports := ref.imports.map fun i => toString i.module
    related_declarations := names ((ref.constants.filter (fun c => c.name != n)).map (·.name))
  }
  if ref.isModule then return { report with detail := "expected an ordinary file" }
  let some goal := theoremAt ref n
    | return { report with status := "missing_target", detail := "no such template theorem" }
  let report := { report with type_hash := toString (hash goal.type) }
  if !goal.value.hasSorry || goal.type.hasSorry || goal.value.hasSyntheticSorry then
    return { report with detail := "expected an explicit proof hole and no hole in the type" }
  if ref.constants.any isAxiom then
    return { report with detail := "template declares a local axiom" }
  let task : ModuleData ← match solution with
    | none => pure ref
    | some path => do
      let (data, _) ← readModuleData ⟨path⟩
      pure data
  if task.isModule || task.imports != ref.imports then
    return { report with status := "dependency_changed", detail := "different imports or module mode" }
  let some candidate := theoremAt task n
    | return { report with status := "missing_target", detail := "no such submitted theorem" }
  if goal.levelParams != candidate.levelParams || !Expr.equal goal.type candidate.type then
    return { report with status := "target_changed", detail := "different elaborated type or universes" }
  let report := { report with
    direct_dependencies := names candidate.value.getUsedConstants
    local_axioms := names ((task.constants.filter isAxiom).map ConstantInfo.name)
  }
  let mut locals : Std.HashMap Name ConstantInfo := {}
  for c in task.constants do
    if locals.contains c.name || c.isUnsafe || c.isPartial then
      return { report with status := "dependency_changed", detail := s!"unsupported local {c.name}" }
    locals := locals.insert c.name c
  -- In particular this pins the local density definition in task 029 and
  -- the class declarations and constructors in 050.
  if solution.isSome then
    for c in ref.constants do
      if c.name != n then
        let some d := locals[c.name]?
          | return { report with status := "dependency_changed", detail := s!"missing {c.name}" }
        if !sameLocal c d then
          return { report with status := "dependency_changed", detail := s!"modified {c.name}" }
  let base ← importModules ref.imports {} (loadExts := false)
  if (base.toKernelEnv.find? n).isSome then
    return { report with
      status := "dependency_changed"
      imported_target := true
      detail := "target already present in imported environment" }
  -- A separate leakage diagnostic. Expr's BEq ignores bound variable names.
  -- This does not infer mathematical equivalence or normalize definitions.
  let matching : Array Name := base.constants.fold (init := #[]) fun acc name info =>
    match info with
    | .thmInfo th =>
      if th.type == goal.type then acc.push name else acc
    | _ => acc
  let report := { report with matching_imported_types := names matching }
  for c in task.constants do
    if let some prev := base.toKernelEnv.find? c.name then
      if !sameLocal c prev then
        return { report with status := "dependency_changed", detail := s!"name collision {c.name}" }
      locals := locals.erase c.name
  try
    let checked ← Lean.Environment.replay locals base
    let some (.thmInfo proved) := checked.toKernelEnv.find? n
      | return { report with status := "replay_failed", detail := "theorem absent after replay" }
    if goal.levelParams != proved.levelParams || !Expr.equal goal.type proved.type then
      return { report with status := "target_changed", detail := "kernel target differs" }
    -- This is the environment-explicit form of Lean.collectAxioms (v4.28.0-rc1).
    let (_, state) := ((Lean.CollectAxioms.collect n).run checked).run {}
    let report := { report with replayed := true, axioms := names state.axioms }
    if solution.isNone && !state.axioms.contains `sorryAx then
      return { report with detail := "no placeholder in replayed proof" }
    if !report.local_axioms.isEmpty ||
        state.axioms.any (fun a => !permitted a && !(solution.isNone && a == `sorryAx)) then
      return { report with status := "forbidden_axiom", detail := "axiom outside the allowlist" }
    return { report with status := if solution.isNone then "template_ok" else "verified" }
  catch e =>
    return { report with status := "replay_failed", detail := toString e }

def inspect (args : List String) : IO Report := do
  try
    initSearchPath (← findSysroot)
    match args with
    | [target, original] => inspectFiles target original none
    | [target, original, answer] => inspectFiles target original (some answer)
    | _ => throw <| IO.userError "expected TARGET TEMPLATE.olean [ANSWER.olean]"
  catch e =>
    return { status := "environment_error", target := args.headD "", detail := toString e }

end AIL

def main (args : List String) : IO Unit := do
  let report ← AIL.inspect args
  IO.println ("AIL_JSON:" ++ (toJson report).compress)

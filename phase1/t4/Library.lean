import Lean
import Lean.Replay
import Lean.Util.CollectAxioms

/-!
Offline diagnostics only. Candidate names are data, never Lean commands.
Use the ordinary-file import mode from phase1/Inspect.lean. Trace is called
only on newly compiled files which passed the independent T2 inspector.
-/

open Lean

private def inventory (source dest : String) (modules : List String) : IO Unit := do
  let imports := modules.toArray.map fun s => ({ module := s.toName } : Import)
  let env ← importModules imports {} (loadExts := false)
  let names ← IO.FS.lines source
  let mut data := ByteArray.emptyWithCapacity names.size
  for s in names do
    let n := s.toName
    let byte : UInt8 := match env.toKernelEnv.find? n with
      | some (.thmInfo _) => 2
      | some _ => 1
      | none => 0
    data := data.push byte
  IO.FS.writeBinFile dest data

private def closure (env : Environment) (expr : Expr) : NameSet :=
  let run : CollectAxioms.M Unit := expr.getUsedConstants.forM CollectAxioms.collect
  ((run.run env).run {}).2.visited

private def sorted (names : Array Name) : Array String :=
  (names.qsort Name.lt).map toString

private def traceProof (path target names : String) : IO Unit := do
  let (task, _) ← readModuleData ⟨path⟩
  let base ← importModules task.imports {} (loadExts := false)
  let n := target.toName
  if task.isModule || (base.toKernelEnv.find? n).isSome then
    throw <| IO.userError "unexpected module or imported target"
  let mut locals : Std.HashMap Name ConstantInfo := {}
  for c in task.constants do
    if (base.toKernelEnv.find? c.name).isNone then
      locals := locals.insert c.name c
  let checked ← Lean.Environment.replay locals base
  let some (.thmInfo th) := checked.toKernelEnv.find? n
    | throw <| IO.userError "missing theorem"
  let pool := (← IO.FS.lines names).map String.toName
  let proof := closure checked th.value
  let goal := closure checked th.type
  let report := Json.mkObj [
    ("target", toJson target),
    ("direct", toJson (sorted th.value.getUsedConstants)),
    ("type_direct", toJson (sorted th.type.getUsedConstants)),
    ("proof_closure_hits", toJson (sorted (pool.filter proof.contains))),
    ("type_closure_hits", toJson (sorted (pool.filter goal.contains)))]
  IO.println ("AIL_TRACE:" ++ report.compress)

def main (args : List String) : IO Unit := do
  initSearchPath (← findSysroot)
  match args with
  | "inventory" :: source :: dest :: modules => inventory source dest modules
  | ["trace", path, target, names] => traceProof path target names
  | _ => throw <| IO.userError "inventory NAMES MASK IMPORTS... | trace OLEAN TARGET NAMES"

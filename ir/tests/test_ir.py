"""HW4 slide requirements + Funny/semantic regression. Run from repository root."""
import copy
import json
from pathlib import Path

import pytest

from ir import (IRCompileError, compile_ast, compile_source, format_ir, build_cfg,
                cfg_dot, interference_graph, interference_dot, greedy_color, liveness,
                optimize, execute)
from ir.cli import main
from ir.optimize import OPTIMIZATIONS
from semantic.analyzer import analyze_source

BASE = Path(__file__).parent / "examples"
ALL = {"const", "algebraic", "dce"}


def load(file):
    return compile_source((BASE / file).read_text(encoding="utf-8"))


def outcome(module, name, args, **opts):
    try:
        return ("ok", execute(module, name, *args, **opts))
    except (ZeroDivisionError, OverflowError, IndexError, AssertionError, RuntimeError, ValueError) as exc:
        return ("exception", type(exc).__name__, str(exc))


@pytest.mark.parametrize("file", sorted(p.name for p in BASE.glob("*.funny")))
def test_examples_are_real_funny_and_annotated(file):
    src = (BASE / file).read_text()
    sem = analyze_source(src)
    assert sem.errors == [], [x.message for x in sem.errors]
    assert sem.ast["type"] == "Program"
    ir = compile_ast(sem.ast)
    assert ir["functions"]
    assert all(f["instructions"][-1]["op"] == "return" for f in ir["functions"].values())
    assert json.loads(json.dumps(ir)) == ir


@pytest.mark.parametrize("file,function,arguments", [
    ("slide_arithmetic.funny", "f", (x,)) for x in [-2147483648, -100, -1, 0, 1, 17, 2147483647]
] + [
    ("slide_control.funny", "f", (x,)) for x in [-3, 0, 1, 19]
] + [
    ("branch.funny", "choose", (x,)) for x in [-5, -1, 0, 1, 6]
] + [
    ("while.funny", "count", (x,)) for x in [0, 1, 2, 10]
] + [
    ("calls.funny", "total", (x,)) for x in [-7, 0, 1, 20]
] + [
    ("calls.funny", "triple", (x,)) for x in [-7, 0, 1, 20]
] + [
    ("arrays.funny", "update", ([3, 4, 5], i)) for i in [0, 1, 2]
] + [
    ("arrays.funny", "read", ([7],)),
    ("booleans.funny", "check", (0,)),
    ("booleans.funny", "check", (-1,)),
    ("booleans.funny", "check", (8,)),
    ("booleans.funny", "impl", (-99,)),
    ("booleans.funny", "impl", (1,)),
    ("short_circuit.funny", "short", (0,)),
    ("short_circuit.funny", "short", (-2,)),
    ("short_circuit.funny", "short", (2,)),
    ("division.funny", "f", (3,)),
    ("division.funny", "f", (0,)),
    ("division.funny", "trap", (0,)),
    ("contracts.funny", "f", (1,)),
    ("cse.funny", "f", (3, 4)),
    ("changed_values.funny", "f", (7, 9)),
    ("constant_across_branch.funny", "f", (-1,)),
    ("constant_across_branch.funny", "f", (1,)),
    ("infer.funny", "f", ([5, 4],)),
])
def test_execution_before_after_equal(file, function, arguments):
    original = load(file)
    for flags in [set(), {"const"}, {"algebraic"}, {"dce"}, {"cse"}, ALL, set(OPTIMIZATIONS)]:
        improved = optimize(original, flags)
        assert outcome(original, function, arguments) == outcome(improved, function, arguments), (file, flags)


def test_slide_arithmetic_metrics_exact_and_text():
    original = load("slide_arithmetic.funny")
    optimized = optimize(original, ALL)
    before, after = [m["instructions"] for m in (original["functions"]["f"], optimized["functions"]["f"])]
    # slide 18 counts the arithmetic *body only*. Actual Funny appends return.
    assert (len(before), len(after)) == (8, 4)
    assert sum("$t" in i.get("dest", "") for i in before) == 4
    assert sum("$t" in i.get("dest", "") for i in after) == 2
    text = format_ir(optimized)
    assert "$t3 = x + 6" in text
    assert "$t4 = $t3 + 6" in text
    assert "return r" in text
    assert execute(optimized, "f", 8) == (20,)


def test_slide_control_has_two_colors_and_branches():
    optimized = optimize(load("slide_control.funny"), ALL)
    fn = optimized["functions"]["f"]
    cfg = build_cfg(fn)
    assert any(len(b["successors"]) == 2 for b in cfg["blocks"])
    ig = interference_graph(fn)
    assert greedy_color(ig)["color_count"] == 2
    assert execute(optimized, "f", 1) == (13,)
    assert execute(optimized, "f", 0) == (0,)
    assert '->' in cfg_dot(fn)
    assert '--' in interference_dot(fn)



def test_one_slides_function_satisfies_all_three_checklist_metrics():
    """The same f(x) has slide-18 arithmetic metrics and slide-20 coloring."""
    original = load("slide_control.funny")
    optimized = optimize(original, ALL)
    before = original["functions"]["f"]["instructions"]
    after = optimized["functions"]["f"]["instructions"]

    def arithmetic_prefix(instructions):
        # The branch condition begins with x > 0.  Everything before it is
        # exactly the arithmetic fragment from slide 18.
        idx = next(i for i, ins in enumerate(instructions)
                   if ins["op"] == "binop" and ins.get("operator") == ">")
        return instructions[:idx]

    arithmetic_before = arithmetic_prefix(before)
    arithmetic_after = arithmetic_prefix(after)
    temps = lambda ins: len({x["dest"] for x in ins
                             if x.get("dest", "").startswith("$t")})
    assert (len(arithmetic_before), len(arithmetic_after)) == (7, 3)
    assert (temps(arithmetic_before), temps(arithmetic_after)) == (4, 2)
    assert greedy_color(interference_graph(optimized["functions"]["f"]))["color_count"] == 2
    # Full IR includes comparison, branch, labels and return: don't call it 7→3.
    assert (len(before), len(after)) == (16, 12)
    for x in (-10, 0, 1, 17):
        assert execute(original, "f", x) == execute(optimized, "f", x)


def test_leader_edges_and_fallthrough():
    fake = {"name": "f", "types": {"a": "int", "b": "int"}, "instructions": [
        {"op": "copy", "dest": "a", "args": [{"kind": "const", "value": 1, "type": "int"}]},
        {"op": "branch", "args": [{"kind": "var", "name": "a", "type": "int"}], "true": "L1", "false": "L2"},
        {"op": "label", "label": "L2"},
        {"op": "copy", "dest": "b", "args": [{"kind": "const", "value": 3, "type": "int"}]},
        {"op": "label", "label": "L1"},
        {"op": "return", "args": [{"kind": "var", "name": "a", "type": "int"}]},
    ]}
    cfg = build_cfg(fake)
    assert [b["start"] for b in cfg["blocks"]] == [0, 2, 4]
    assert cfg["blocks"][0]["successors"] == ["B3", "B2"]
    assert cfg["blocks"][1]["successors"] == ["B3"]
    assert cfg["blocks"][2]["successors"] == []


def test_loop_liveness_back_edge():
    fn = load("while.funny")["functions"]["count"]
    cfg = build_cfg(fn)
    lv = liveness(fn, cfg)
    assert any(b["id"] in b["successors"] or any(x["start"] < b["start"] for x in cfg["blocks"]
               if x["id"] in b["successors"]) for b in cfg["blocks"])
    assert any("i" in lv["live_in"][b["id"]] for b in cfg["blocks"])


def test_graph_edges_and_greedy_color_safe():
    for file in ["slide_arithmetic.funny", "slide_control.funny", "while.funny", "calls.funny", "arrays.funny"]:
        functions = optimize(load(file), ALL)["functions"]
        for fn in functions.values():
            ig = interference_graph(fn)
            coloring = greedy_color(ig)
            assert all(coloring["colors"][a] != coloring["colors"][b] for a, b in ig["edges"])
            assert coloring["color_count"] <= len(ig["nodes"])
            assert all("in" in b and "out" in b for b in ig["liveness"]["blocks"].values())


def test_spill_metric():
    graph = {"adjacency": {"a": ["b", "c"], "b": ["a", "c"], "c": ["a", "b"]}}
    colors = greedy_color(graph, register_limit=2)
    assert colors["color_count"] == 3
    assert len(colors["spills"]) == 1
    assert greedy_color(graph, register_limit=3)["spills"] == []


def test_flags_default_off_and_independent():
    orig = load("slide_arithmetic.funny")
    no_opt = optimize(orig, set())
    assert format_ir(orig) == format_ir(no_opt)
    for flag in OPTIMIZATIONS:
        assert format_ir(optimize(orig, {flag}))
    with pytest.raises(ValueError, match="unknown"):
        optimize(orig, {"nonexistent"})


def test_constant_propagation_and_fold():
    fn = optimize(load("slide_arithmetic.funny"), {"const"})["functions"]["f"]
    assert any(i["op"] == "copy" and i["args"][0].get("value") == 6 for i in fn["instructions"])


def test_algebraic_and_dce():
    fn = optimize(load("slide_arithmetic.funny"), {"algebraic", "dce"})["functions"]["f"]
    assert all(not (i["op"] == "binop" and i["operator"] == "*" and
                    any(a.get("value") == 1 for a in i["args"])) for i in fn["instructions"])


def test_cse_combines_only_same_values():
    before = load("cse.funny")
    after = optimize(before, {"cse"})
    count = lambda fn: sum(i["op"] == "binop" and i.get("operator") == "+" for i in fn["instructions"])
    assert count(after["functions"]["f"]) < count(before["functions"]["f"])
    for a, b in [(1, 2), (7, 11), (-1, 4)]:
        assert execute(before, "f", a, b) == execute(after, "f", a, b)


def test_cse_invalidated_when_operand_overwritten():
    original = load("changed_values.funny")
    after = optimize(original, {"cse"})
    for a, b in [(1, 2), (3, 4), (-5, 2)]:
        assert execute(after, "f", a, b) == execute(original, "f", a, b)


def test_traps_remain_observable_after_dce():
    before = load("division.funny")
    after = optimize(before, ALL)
    assert outcome(before, "trap", (0,))[0] == "exception"
    assert outcome(after, "trap", (0,)) == outcome(before, "trap", (0,))
    assert any(i["op"] == "binop" and i.get("operator") == "/" for i in after["functions"]["trap"]["instructions"])


def test_constant_division_by_zero_not_folded():
    src = "f() returns r: int { r = 1 / 0; }"
    opt = optimize(compile_source(src), ALL)
    assert any(i["op"] == "binop" and i["operator"] == "/" for i in opt["functions"]["f"]["instructions"])
    with pytest.raises(ZeroDivisionError): execute(opt, "f")


def test_short_circuit_does_not_divide_by_zero():
    src = load("short_circuit.funny")
    for flags in [set(), ALL, set(OPTIMIZATIONS)]:
        assert execute(optimize(src, flags), "short", 0) == (1,)


def test_arrays_use_value_semantics_and_bounds_check():
    mod = optimize(load("arrays.funny"), ALL)
    arr = [3, 4, 5]
    assert execute(mod, "update", arr, 1) == ([3, 14, 5], 3)
    assert arr == [3, 4, 5]
    with pytest.raises(IndexError): execute(mod, "update", arr, 3)
    with pytest.raises(IndexError): execute(mod, "update", arr, -1)


def test_assert_assume_behavior_and_formula_metadata():
    mod = load("contracts.funny")
    assert "positive" in mod["formulas"]
    fn = mod["functions"]["f"]
    assert fn["contracts"]["requires"] and fn["contracts"]["ensures"]
    assert execute(mod, "f", 3) == (4,)
    with pytest.raises(AssertionError):
        execute(mod, "f", -3)
    with pytest.raises(AssertionError):
        execute(mod, "f", -3, assume_enabled=True)


def test_only_annotated_ast_is_accepted():
    code = (BASE / "branch.funny").read_text()
    ast = analyze_source(code).ast
    assert compile_ast(ast)
    from parser.parser import parse_source
    untyped = parse_source(code).ast
    with pytest.raises(IRCompileError, match="missing HW3 type"):
        compile_ast(untyped)


@pytest.mark.parametrize("code", [
    "f() returns r: int { r = x; }",
    "f(x: int) returns r: int { x = 4; r = x; }",
    "f() returns r: int[] { r = 3; }",
    "f() returns r: int { r = missing(1); }",
    "function f() returns int { return 1; }",
])
def test_invalid_source_never_produces_ir(code):
    with pytest.raises(IRCompileError): compile_source(code)


def test_unbounded_quantifier_in_executable_predicate_explicitly_rejected():
    code = "f() returns r: int { r = 1; assert forall(i: int | i > 0); }"
    sem = analyze_source(code)
    assert not sem.errors
    with pytest.raises(IRCompileError, match="unbounded"):
        compile_ast(sem.ast)


def test_json_ast_cli_and_graph_exports(tmp_path, capsys):
    source = BASE / "slide_control.funny"
    data = analyze_source(source.read_text()).to_dict()
    ast_path = tmp_path / "typed.json"
    ast_path.write_text(json.dumps(data))
    output = tmp_path / "output.json"
    assert main(["--ast-json", str(ast_path), "--opt=const,algebraic,dce",
                 "--dump-ir", "--dump-ir-opt", "--json", str(output),
                 "--cfg-dot", str(tmp_path / "cfg.dot"), "--igraph-dot", str(tmp_path / "interference.dot"),
                 "--registers", "1"]) == 0
    captured = capsys.readouterr()
    assert "=== IR BEFORE ===" in captured.out
    assert "=== IR AFTER ===" in captured.out
    result = json.loads(output.read_text())
    assert result["metrics"]["f"]["colors"] == 2
    assert result["coloring_after"]["f"]["spills"]
    assert (tmp_path / "cfg_f.dot").read_text().startswith("digraph")
    assert (tmp_path / "interference_f.dot").read_text().startswith("graph")


def test_cli_refuses_invalid_semantics_and_bad_json(tmp_path, capsys):
    bad = tmp_path / "bad.funny"
    bad.write_text("f() returns r: int { r = z; }")
    assert main([str(bad), "--dump-ir"]) == 1
    assert "undeclared" in capsys.readouterr().err
    bad_ast = tmp_path / "bad.json"
    bad_ast.write_text(json.dumps({"ast": None, "errors": [{"message": "bad"}]}))
    assert main(["--ast-json", str(bad_ast)]) == 1
    assert "contains errors" in capsys.readouterr().err


def test_io_can_roundtrip_ast_json(tmp_path):
    src = (BASE / "calls.funny").read_text()
    ast = analyze_source(src).ast
    mod = compile_ast(json.loads(json.dumps(ast)))
    assert execute(mod, "triple", 10) == (31,)


def test_loop_invariants_preserved_for_verification():
    f = load("while.funny")["functions"]["count"]
    assert len(f["loop_invariants"]) == 1
    assert f["loop_invariants"][0]["header"] in [
        inst["label"] for inst in f["instructions"] if inst["op"] == "label"]
    assert f["loop_invariants"][0]["predicates"][0]["expression"]["inferred_type"] == "bool"


def test_requires_ensures_quantifiers_preserved_without_executable_lowering():
    src = (Path(__file__).parents[2] / "semantic/tests/presentation/positive/pos_requires_ensures.funny").read_text()
    mod = compile_source(src)
    assert "positive" in mod["formulas"]
    assert mod["functions"]["count"]["contracts"]["ensures"]
    assert execute(mod, "count", 10) == (10,)


def test_short_circuit_with_implication():
    mod = load("booleans.funny")
    for n in (-100, 0, 1, 100):
        assert execute(mod, "impl", n) == (1,)


def test_local_dce_preserves_values_live_across_branches():
    mod = optimize(load("constant_across_branch.funny"), ALL)
    for n, expected in ((-1, 8), (0, 8), (1, 7)):
        assert execute(mod, "f", n) == (expected,)


def test_no_optimization_disabled_default_cli(tmp_path):
    output = tmp_path / "test.json"
    assert main([str(BASE / "slide_arithmetic.funny"), "--json", str(output)]) == 0
    payload = json.loads(output.read_text())
    assert payload["ir_before"] == payload["ir_after"]
    assert payload["opts"] == []


def test_presentation_snapshot_exact():
    expected = Path(__file__).parent / "expected"
    for file, function, name in [("slide_arithmetic.funny", "f", "slide_arithmetic"),
                                 ("slide_control.funny", "f", "slide_control")]:
        original = load(file)
        optimized = optimize(original, ALL)
        assert format_ir(original) == (expected / f"{name}_before.ir").read_text()
        assert format_ir(optimized) == (expected / f"{name}_after.ir").read_text()
        fn = optimized["functions"][function]
        assert cfg_dot(fn) == (expected / f"{name}_cfg.dot").read_text()
        assert interference_dot(fn) == (expected / f"{name}_igraph.dot").read_text()

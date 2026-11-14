"""Прямые проверки HW4 по слайдам 7–21 презентации HW4_IR.pptx."""

from pathlib import Path
import json
import subprocess
import sys

import pytest

from ir import (compile_source, format_ir, optimize, execute,
                build_cfg, interference_graph, greedy_color)
from ir.model import IRCompileError
from semantic.analyzer import analyze_source

EXAMPLES = Path(__file__).parent / "examples"
ALL = {"const", "algebraic", "dce", "cse"}


def load(name="slide_f_original.funny"):
    return compile_source((EXAMPLES / name).read_text(encoding="utf-8"))


def test_slide14_example_as_written():
    """function, let, return и параметры без двоеточия — прямо со слайда."""
    program = load()
    assert execute(program, "f", 2) == (14,)
    assert execute(program, "f", -2) == (0,)
    assert execute(program, "f", 0) == (0,)


def test_slide18_metrics():
    raw = load()["functions"]["f"]["instructions"]
    opt = optimize(load(), {"const", "algebraic", "dce"})["functions"]["f"]["instructions"]
    # Слайд 18 считает только вычисления до проверки x > 0.
    def arithmetic(code):
        end = next(i for i, ins in enumerate(code)
                   if ins["op"] == "binop" and ins.get("operator") == ">")
        return code[:end]

    before, after = arithmetic(raw), arithmetic(opt)
    assert (len(before), len(after)) == (7, 3)
    assert (sum(x.get("dest", "").startswith("$t") for x in before),
            sum(x.get("dest", "").startswith("$t") for x in after)) == (4, 2)
    # Полный IR включает if, метки и return.
    assert (len(raw), len(opt)) == (13, 9)


def test_slide16_cfg_and_slide20_coloring():
    fn = optimize(load(), ALL)["functions"]["f"]
    cfg = build_cfg(fn)
    assert len(cfg["blocks"]) == 3
    assert cfg["blocks"][0]["successors"] == ["B2", "B3"]
    assert cfg["blocks"][1]["successors"] == []
    assert cfg["blocks"][2]["successors"] == []
    graph = interference_graph(fn)
    colored = greedy_color(graph)
    assert colored["color_count"] == 2
    assert all(colored["colors"][a] != colored["colors"][b]
               for a, b in graph["edges"])


@pytest.mark.parametrize("x", [-8, -1, 0, 1, 2, 15, 100])
@pytest.mark.parametrize("flags", [set(), {"const"}, {"algebraic"}, {"dce"}, {"cse"}, ALL])
def test_slide21_equivalence(x, flags):
    """На одних и тех же входах результат до и после совпадает."""
    before = load()
    after = optimize(before, flags)
    assert execute(before, "f", x) == execute(after, "f", x)


@pytest.mark.parametrize("x,expected", [(-3, 0), (0, 0), (1, 1), (8, 8)])
def test_loop_and_return(x, expected):
    before = load("slide_loop_var.funny")
    after = optimize(before, ALL)
    assert execute(before, "count", x) == (expected,)
    assert execute(after, "count", x) == (expected,)


def test_shadowed_variables_have_different_names():
    before = load("slide_var_shadow.funny")
    fn = before["functions"]["f"]
    names = [item["name"] for item in fn["locals"]]
    assert len(names) == 2 and len(set(names)) == 2
    for x in (0, 2, 7):
        assert execute(before, "f", x) == (2 * x + 1,)
        assert execute(optimize(before, ALL), "f", x) == (2 * x + 1,)


@pytest.mark.parametrize("source,diagnostic", [
    ("function f() returns r: int { return true; }", "return value 1"),
    ("function f() returns r: int { return 1, 2; }", "return expects 1"),
    ("function f() returns r: int { let a: bool = 2; return 0; }", "cannot assign"),
])
def test_hw3_errors_stop_hw4(source, diagnostic):
    found = analyze_source(source)
    assert any(diagnostic in e.message for e in found.errors)
    with pytest.raises(IRCompileError, match="cannot generate IR"):
        compile_source(source)


def test_slide_cli_flags_and_json(tmp_path):
    sample = EXAMPLES / "slide_f_original.funny"
    dump = tmp_path / "result.json"
    proc = subprocess.run([sys.executable, "-m", "ir.cli", str(sample),
                           "--dump-ir", "--dump-ir-opt", "--opt=const,algebraic,dce,cse",
                           "--cfg-dot", str(tmp_path / "cfg.dot"),
                           "--igraph-dot", str(tmp_path / "igraph.dot"),
                           "--json", str(dump)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "=== IR BEFORE ===" in proc.stdout
    assert "=== IR AFTER ===" in proc.stdout
    data = json.loads(dump.read_text())
    assert data["metrics"]["f"]["blocks"] == 3
    assert data["metrics"]["f"]["colors"] == 2
    assert (tmp_path / "cfg_f.dot").exists()
    assert (tmp_path / "igraph_f.dot").exists()


def test_hw3_ast_json_to_hw4(tmp_path):
    source = (EXAMPLES / "slide_f_original.funny").read_text()
    checked = analyze_source(source)
    assert not checked.errors
    assert checked.ast["functions"][0]["body"]["type"] == "Block"
    path = tmp_path / "semantic.json"
    path.write_text(json.dumps(checked.to_dict()))
    proc = subprocess.run([sys.executable, "-m", "ir.cli", "--ast-json", str(path),
                           "--dump-ir-opt", "--opt=const,algebraic,dce"],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "return 0" in proc.stdout


def test_no_opt_changes_nothing():
    original = load()
    assert format_ir(optimize(original, set())) == format_ir(original)


def test_slide_example_files_match():
    """При изменении генератора не забываем обновить эталонные дампы."""
    path = Path(__file__).parent.parent / "examples"
    before = load()
    after = optimize(before, {"const", "algebraic", "dce"})
    assert (path / "slide_f_original_before.ir").read_text() == format_ir(before) + "\n"
    assert (path / "slide_f_original_after.ir").read_text() == format_ir(after) + "\n"

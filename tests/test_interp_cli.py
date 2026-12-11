import json
from pathlib import Path

import pytest

from funny import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("options", [[], ["--opt", "const,algebraic,dce,cse"]])
@pytest.mark.parametrize("source,args,expected", [
    ("examples/sqrt.funny", ["17"], 4),
    ("examples/reverse.funny", ["[1,2,3,4]", "4"], [4, 3, 2, 1]),
    ("ir/tests/examples/calls.funny", ["--function", "pair", "--args", "4"], [4, 5]),
    ("ir/tests/examples/bool_arrays.funny", ["--function", "invertFirst", "--args", "[true,false]"], [False, False]),
])
def test_interp_examples(capsys, monkeypatch, tmp_path, options, source, args, expected):
    monkeypatch.chdir(tmp_path)
    if args[0] != "--function":
        args = ["--args", *args]
    assert main(["interp", str(ROOT / source), *options, *args]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == expected
    assert captured.err == ""
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("args,message", [
    ([], "wrong argument count"),
    (["--args", "true"], "expected int argument"),
    (["--args", "2147483648"], "expected int argument"),
    (["--args", "not-json"], "Expecting value"),
    (["--function", "missing", "--args", "1"], "unknown function"),
])
def test_interp_invalid_args(capsys, args, message):
    assert main(["interp", str(ROOT / "examples/sqrt.funny"), *args]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert message in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("source,message", [
    ("main() returns r: int {r=1/0;}", "division by zero"),
    ("main() returns r: int {r=missing;}", "missing"),
    ("main(a: int[]) returns r: int {r=a[0];}", "index out of bounds"),
])
def test_interp_errors(tmp_path, capsys, source, message):
    path = tmp_path / "test.funny"
    path.write_text(source)
    args = ["--args", "[]"] if "a: int[]" in source else []
    assert main(["interp", str(path), *args]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert message in captured.err
    assert "Traceback" not in captured.err


def test_interp_single_function_and_wraparound(tmp_path, capsys):
    path = tmp_path / "test.funny"
    path.write_text("f() returns r: int {r=2147483647+1;}")
    assert main(["interp", str(path)]) == 0
    assert capsys.readouterr().out.strip() == "-2147483648"


def test_interp_contract_flags(tmp_path, capsys):
    path = tmp_path / "test.funny"
    path.write_text("main(n: int) returns r: int {assert 1/n > 0; assume n > 0; r=n;}")
    assert main(["interp", str(path), "--no-assert", "--args", "0"]) == 0
    assert capsys.readouterr().out.strip() == "0"
    assert main(["interp", str(path), "--no-assert", "--assume", "--args", "0"]) == 1
    assert "assume failed" in capsys.readouterr().err

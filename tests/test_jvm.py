import json
from pathlib import Path
import subprocess
import sys

import pytest

from codegen import compile_jvm, run_jvm
from ir import compile_source, execute, OPTIMIZATIONS, optimize
from ir.model import IRCompileError

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "ir" / "tests" / "examples"
SOURCE = "\n".join((EXAMPLES / p).read_text() for p in ("arrays.funny", "calls.funny", "bool_arrays.funny", "short_circuit.funny", "contracts.funny")) + """
nested(a: int[][], i: int, j: int) returns r: int[][] uses row: int[] {
    r = a;
    row = r[i];
    row[j] = row[j] + 1;
    r[i] = row;
}
immutable(a: int[]) returns original: int[], changed: int[] {
    original = a;
    changed = a;
    changed[0] = 123;
}
quotient(a: int, b: int) returns r: int {r = a / b;}
unusedDivision(a: int) returns r: int uses x: int {x = 1 / a; r = 5;}
compareFlags(a: bool[][], b: bool[][]) returns r: bool {r = a == b;}
loop(n: int) returns r: int {r=0; while(r<n) {r=r+1;}}
recursive(n: int) returns r: int {if (n <= 1) r=1; else r=n*recursive(n-1);}
booleanTrap(n: int) returns r: int {assert n != 0 and 1/n >= 0; r=n;}
assumption(n: int) returns r: int {assume 1/n >= 0; r=n;}
"""


@pytest.fixture(scope="module", params=[set(), OPTIMIZATIONS], ids=["raw", "optimized"])
def compiled(request, tmp_path_factory):
    output = tmp_path_factory.mktemp("jvm")
    path = compile_jvm(SOURCE, output, flags=request.param)
    assert path.read_bytes()[:4] == b"\xca\xfe\xba\xbe"
    assert path.read_bytes()[6:8] == b"\x00\x34"
    return output, optimize(compile_source(SOURCE), request.param)


@pytest.mark.parametrize("fn,args,expected", [
    ("pair", [4], [4, 5]), ("total", [4], 9), ("triple", [4], 13),
    ("update", [[1, 2], 0], [[11, 2], 2]), ("immutable", [[1, 2]], [[1, 2], [123, 2]]),
    ("read", [[12]], 12), ("sameIntegers", [[1], [1]], True),
    ("equalFlags", [[True], [False]], False), ("differentFlags", [[True], [False]], True),
    ("invertFirst", [[True, False]], [False, False]), ("choose", [False], 20),
    ("nested", [[[1, 2], [3]], 0, 1], [[1, 3], [3]]),
    ("compareFlags", [[[True]], [[True]]], True), ("compareFlags", [[[True]], [[False]]], False),
    ("loop", [9], 9), ("loop", [-1], 0), ("recursive", [5], 120),
    ("short", [0], 1), ("f", [4], 5), ("quotient", [-7, 3], -2),
    ("quotient", [7, -3], -2), ("assumption", [0], 0),
])
def test_jvm_results(compiled, fn, args, expected):
    output, ir = compiled
    result = run_jvm(output, args=args, function=fn)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == expected
    if fn != "assumption":
        ir_result = execute(ir, fn, *args)
        assert (ir_result[0] if len(ir_result) == 1 else list(ir_result)) == expected


@pytest.mark.parametrize("fn,args,error", [
    ("quotient", [1, 0], "ArithmeticException"),
    ("quotient", [-2147483648, -1], "ArithmeticException"),
    ("unusedDivision", [0], "ArithmeticException"),
    ("update", [[1], -1], "ArrayIndexOutOfBoundsException"),
    ("read", [[]], "ArrayIndexOutOfBoundsException"),
    ("booleanTrap", [0], "AssertionError"),
])
def test_jvm_exceptions(compiled, fn, args, error):
    result = run_jvm(compiled[0], args=args, function=fn)
    assert result.returncode != 0
    assert error in result.stderr


def test_checks_flags(tmp_path):
    src = "main(n: int) returns r: int {assert 1/n > 0; assume n > 0; r=n;}"
    compile_jvm(src, tmp_path, assertions=False)
    assert run_jvm(tmp_path, args=[0]).stdout.strip() == "0"
    compile_jvm(src, tmp_path, assertions=False, assumptions=True)
    r = run_jvm(tmp_path, args=[0])
    assert r.returncode != 0 and "AssertionError" in r.stderr


@pytest.mark.parametrize("src", [
    "f(a: int) returns r: int {a=1; r=a;}",
    "f(a: int[]) returns r: int[] {a[0]=1; r=a;}",
    "f(a: bool) returns r: int {r=a;}",
    "f(a: int) returns r: int {r=missing;}",
])
def test_semantic_errors_before_jvm(src, tmp_path):
    with pytest.raises(IRCompileError, match=r"semantic \d+:\d+"):
        compile_jvm(src, tmp_path)
    assert not list(tmp_path.glob("*.class"))


@pytest.mark.parametrize("example,args,expected", [("sqrt", ["10"], 3), ("reverse", ["[1,2,3,4]", "4"], [4, 3, 2, 1])])
def test_cli_examples(tmp_path, example, args, expected):
    r = subprocess.run([sys.executable, str(ROOT / "funny.py"), "run", str(ROOT / "examples" / f"{example}.funny"), "-o", str(tmp_path), "--args", *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == expected
    assert (tmp_path / "FunnyProgram.class").exists()
    assert (tmp_path / "funny-runtime.jar").exists()


@pytest.mark.parametrize("flags", [set(), OPTIMIZATIONS])
def test_int32_literals_and_constant_folding(tmp_path, flags):
    source = """
    main() returns a: bool, b: bool, c: int, d: int {
        a = 4294967296 == 0;
        b = 2147483648 < 0;
        c = 4294967297 * 5;
        d = 4294967297 / 4294967297;
    }
    """
    expected = [True, True, 5, 1]
    module = optimize(compile_source(source), flags)
    assert list(execute(module, "main")) == expected
    compile_jvm(source, tmp_path, flags=flags)
    result = run_jvm(tmp_path)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == expected


def test_formula_index_bounds(tmp_path):
    source = """
    valid(a: int[], i: int) => a[i] == 1;
    main(a: int[], i: int) returns r: int {
        assert valid(a, i);
        r = 1;
    }
    """
    module = compile_source(source)
    with pytest.raises(IndexError):
        execute(module, "main", [1], -1)
    compile_jvm(source, tmp_path)
    assert "ArrayIndexOutOfBoundsException" in run_jvm(tmp_path, args=[[1], -1]).stderr
    assert run_jvm(tmp_path, args=[[1], 0]).stdout.strip() == "1"


@pytest.mark.parametrize("name", ["class", "String", "Object", "System", "ImmutableIntArray", "_", "bad-name"])
def test_reserved_class_names(tmp_path, name):
    with pytest.raises(ValueError, match="reserved Java class name"):
        compile_jvm("main() returns r: int {r=1;}", tmp_path, class_name=name)
    assert not list(tmp_path.iterdir())


def test_custom_class_and_java_output(tmp_path):
    source = "main() returns r: int {r=2;}"
    compile_jvm(source, tmp_path, class_name="CustomProgram", emit_java=True)
    assert (tmp_path / "CustomProgram.java").is_file()
    assert run_jvm(tmp_path, class_name="CustomProgram").stdout.strip() == "2"
    compile_jvm(source, tmp_path, class_name="CustomProgram")
    assert not (tmp_path / "CustomProgram.java").exists()

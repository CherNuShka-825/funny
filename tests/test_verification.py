import ctypes.util
from pathlib import Path
import shutil

import pytest

from verification import solve, verification_conditions
from ir.model import IRCompileError

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("z3") and not ctypes.util.find_library("z3"), reason="Z3 not installed")


@pytest.mark.parametrize("example,expected", [("sqrt_verified", "unsat"), ("reverse_verified", "unsat"), ("bad", "sat"), ("sqrt", "sat"), ("reverse", "sat")])
def test_example_proof(example, expected):
    vcs = verification_conditions((ROOT / "examples" / f"{example}.funny").read_text())
    status, model = solve(vcs["main"])
    assert status == expected
    assert bool(model) == (expected == "sat")


@pytest.mark.parametrize("source,expected", [
    ("f(n: int) returns r: int ensures r == n + 1 {r=n+1;}", "unsat"),
    ("f(n: int) returns r: int ensures r >= 0 {if (n>=0) r=n; else r=-n;}", "unsat"),
    ("f(n: int) returns r: int {r=1/n;}", "sat"),
    ("f(n: int) requires n!=0 returns r: int {r=1/n;}", "unsat"),
    ("f(a: int[]) returns r: int {r=a[0];}", "sat"),
    ("f(a: int[]) requires length(a)>0 returns r: int {r=a[0];}", "unsat"),
    ("f(n: int) returns r: int {assert n>0; r=n;}", "sat"),
    ("f(n: int) returns r: int ensures r>0 {assume n>0; r=n;}", "unsat"),
    ("function f(n) returns r ensures r>=0 {if(n>=0) {return n;} return -n;}", "unsat"),
])
def test_wp(source, expected):
    assert solve(verification_conditions(source)["f"])[0] == expected


def test_loop_without_invariant():
    with pytest.raises(IRCompileError, match="invariant required"):
        verification_conditions("f(n: int) returns r: int {r=0; while(r<n) r=r+1;}")

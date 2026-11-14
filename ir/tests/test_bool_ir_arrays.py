"""HW4 bool arrays: optimizer may not change comparisons, branches or copies."""
import copy
import itertools

import pytest

from ir import compile_source, execute, optimize

ALL = {"const", "algebraic", "dce", "cse"}

SOURCES = {
    "compare": "eq(a: bool[], b: bool[]) returns r: bool {r = a == b;}",
    "different": "ne(a: int[], b: int[]) returns r: bool {r = a != b;}",
    "update": "upd(a: bool[], i: int) returns r: bool[] {r = a; r[i] = true;}",
    "length": "size(a: bool[]) returns r: int {r = length(a);}",
    "read": "read(a: bool[], i: int) returns r: bool {r = a[i];}",
    "branch": "choose(b: bool) returns r: int {if (b) r = 11; else r = 22;}",
    "logic": "logic(a: bool, b: bool) returns r: bool {r = (a and not b) or false;}",
    "nested": "both(a: bool[], b: bool[]) returns r: bool {r = a == b and length(a) == length(b);}",
    "scalar": "ok(a: bool, b: bool) returns r: bool {r = a == b;}",
}


@pytest.mark.parametrize("program,function,args,expected", [
    ("compare", "eq", ([True, False], [True, False]), (True,)),
    ("compare", "eq", ([True], [False]), (False,)),
    ("compare", "eq", ([], []), (True,)),
    ("compare", "eq", ([True], [True, False]), (False,)),
    ("different", "ne", ([1,2], [1,3]), (True,)),
    ("different", "ne", ([1], [1]), (False,)),
    ("update", "upd", ([False, False], 0), ([True, False],)),
    ("update", "upd", ([True, False], 1), ([True, True],)),
    ("length", "size", ([True, False, True],), (3,)),
    ("read", "read", ([False, True], 1), (True,)),
    ("branch", "choose", (True,), (11,)),
    ("branch", "choose", (False,), (22,)),
    ("logic", "logic", (True, False), (True,)),
    ("logic", "logic", (False, True), (False,)),
    ("nested", "both", ([False], [False]), (True,)),
    ("nested", "both", ([False], [True]), (False,)),
    ("scalar", "ok", (True, False), (False,)),
    ("scalar", "ok", (True, True), (True,)),
])
def test_bool_array_ir_equivalence(program, function, args, expected):
    base = compile_source(SOURCES[program])
    args_before = copy.deepcopy(args)
    actual = execute(base, function, *args)
    assert actual == expected
    assert args == args_before  # Functional copy for array updates
    assert execute(optimize(base, ALL), function, *args) == expected
    for flag in ALL:
        assert execute(optimize(base, {flag}), function, *args) == expected


def test_type_information_is_preserved_in_ir():
    ir = compile_source(SOURCES["compare"])
    fn = ir["functions"]["eq"]
    assert fn["types"]["a"] == "bool[]"
    assert fn["types"]["b"] == "bool[]"
    assert fn["types"]["r"] == "bool"
    assert any(i["op"] == "binop" and i["operator"] == "==" for i in fn["instructions"])


def test_bool_array_semantic_error_stops_ir_generation():
    from ir import IRCompileError
    with pytest.raises(IRCompileError, match="expected int\\[\\], got bool\\[\\]"):
        compile_source("f(x: bool[]) returns r: int[] {r = x;}")


def test_bool_returning_function_in_predicate_and_formula():
    source = ("identity(b: bool) returns r: bool {r = b;} "
              "approved(b: bool) => identity(b); "
              "use(b: bool) returns r: bool {assert identity(b); assert approved(b); r = b;}")
    mod = compile_source(source)
    for flags in (set(), ALL):
        optimized = optimize(mod, flags)
        assert execute(optimized, "use", True) == (True,)
        with pytest.raises(AssertionError):
            execute(optimized, "use", False)

"""HW3 bool/bool[] extension: type unification and positional diagnostics."""
import pytest

from semantic.analyzer import analyze_source, unify_types
from parser.parser import parse_source


def analyze_ok(source):
    checked = analyze_source(source)
    assert checked.errors == [], [e.to_dict() for e in checked.errors]
    assert checked.ast is not None
    return checked.ast["functions"][0]


@pytest.mark.parametrize("a,b,result", [
    ("int", "int", "int"),
    ("bool", "bool", "bool"),
    ("int[]", "int[]", "int[]"),
    ("bool[]", "bool[]", "bool[]"),
    ("int", "bool", None),
    ("int[]", "bool[]", None),
    ("bool", "bool[]", None),
    ("int", "int[]", None),
])
def test_unification_primitive_and_array(a,b,result):
    assert unify_types(a,b) == result
    assert unify_types(b,a) == result


@pytest.mark.parametrize("source, expected", [
    ("f(flag: bool) returns r: bool {r = not flag;}", "bool"),
    ("f(a: bool[], i: int) returns r: bool {r = a[i];}", "bool"),
    ("f(a: bool[]) returns r: int {r = length(a);}", "int"),
    ("f(a: bool[], b: bool[]) returns r: bool {r = a == b;}", "bool"),
    ("f(a: bool[], b: bool[]) returns r: bool {r = a != b;}", "bool"),
    ("f(a: int[], b: int[]) returns r: bool {r = a == b;}", "bool"),
    ("f(a: bool, b: bool) returns r: bool {r = (a and not b) or false;}", "bool"),
    ("f(n: int) returns r: bool {r = n > 0;}", "bool"),
    ("f(i: int, a: bool[]) returns r: bool[] {r = a; r[i] = true;}", "bool[]"),
    ("f(i: int) returns r: bool uses a {a[i] = true; r = a[i];}", "bool"),
    ("f(x: bool) returns r: bool uses local {local = x; r = local;}", "bool"),
    ("f(x: bool[]) returns r: bool[] uses local {local = x; r = local;}", "bool[]"),
])
def test_valid_bool_and_array_programs(source, expected):
    fn = analyze_ok(source)
    assert fn["body"]["statements"][-1]["value"]["inferred_type"] == expected


def test_array_index_update_types_are_annotated():
    fn = analyze_ok("f(a: bool[], i: int) returns r: bool[] {r = a; r[i] = false;}")
    assignment = fn["body"]["statements"][1]
    assert assignment["value"]["type"] == "ArrayUpdate"
    assert assignment["value"]["inferred_type"] == "bool[]"
    assert assignment["original_target"]["inferred_type"] == "bool"


def test_inference_array_bool_from_first_element_assignment():
    fn = analyze_ok("f(i: int) returns r: bool uses tmp {tmp[i] = true; r = tmp[i];}")
    assert fn["locals"][0]["inferred_type"] == "bool[]"
    assert fn["body"]["statements"][0]["value"]["inferred_type"] == "bool[]"


def test_condition_bool_variable_now_has_semantic_type_check():
    assert not analyze_source("f(b: bool) returns r: int {if (b) r = 1; else r = 0;}").errors
    result = analyze_source("f(n: int) returns r: int {if (n) r = 1;}")
    assert len(result.errors) == 1
    assert result.errors[0].phase == "semantic"
    assert "if condition: expected bool, got int" in result.errors[0].message


@pytest.mark.parametrize("source, fragment", [
    ("f(x: bool) returns r: int {r = x;}", "expected int, got bool"),
    ("f(x: int) returns r: bool {r = x;}", "expected bool, got int"),
    ("f(a: bool[]) returns r: int[] {r = a;}", "expected int[], got bool[]"),
    ("f(a: int[], b: bool[]) returns r: bool {r = a == b;}", "matching operand types"),
    ("f(a: int[], b: bool[]) returns r: bool {r = a != b;}", "matching operand types"),
    ("f(a: bool[], i: int) returns r: bool[] {r = a; r[i] = 1;}", "expected bool, got int"),
    ("f(a: int[], i: int) returns r: int[] {r = a; r[i] = false;}", "expected int, got bool"),
    ("f(a: bool[], flag: bool) returns r: bool {r = a[flag];}", "array index: expected int, got bool"),
    ("f(a: bool[]) returns r: bool {r = a;}", "expected bool, got bool[]"),
    ("f(x: bool, n: int) returns r: int {r = x + n;}", "requires int operands"),
    ("f(a: bool[]) returns r: int {r = a[0] + 1;}", "requires int operands"),
    ("g(x: bool[]) returns r: bool {r = x[0];} f(y: int[]) returns r: bool {r = g(y);}", "expected bool[], got int[]"),
    ("f(a: bool[]) returns r: bool[] uses tmp {tmp = a; tmp = 1; r = tmp;}", "expected bool[], got int"),
])
def test_invalid_bool_array_types_have_diagnostics(source, fragment):
    result = analyze_source(source)
    assert result.errors
    assert any(fragment in e.message for e in result.errors), [e.to_dict() for e in result.errors]
    assert all(e.phase == "semantic" and e.pos["line"] > 0 and e.pos["column"] > 0
               for e in result.errors)


def test_errors_continue_without_unrelated_cascades():
    result = analyze_source("f(a: int[], b: bool[]) returns r: bool {r = a == b; r = absent == true;}")
    assert len(result.errors) == 2
    assert "matching operand types" in result.errors[0].message
    assert "undeclared name 'absent'" in result.errors[1].message


def test_bool_array_is_not_a_bare_boolean_condition():
    result = analyze_source("f(a: bool[]) returns r: int {if (a) r = 1;}")
    assert len(result.errors) == 1
    assert "if condition: expected bool, got bool[]" in result.errors[0].message


def test_untyped_local_bad_array_element_assignment_does_not_bind():
    result = analyze_source("f(i: int, a: bool[]) returns r: int uses x {x[i] = a; x = 1; r = x;}")
    # После поддержки вложенных массивов x[i] = a выводит bool[][].
    assert any("expected bool[][], got int" in e.message for e in result.errors)
    assert result.ast["functions"][0]["locals"][0]["inferred_type"] == "bool[][]"

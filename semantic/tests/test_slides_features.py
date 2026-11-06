"""Особенности из презентации HW3, которых нет в исходном Funny."""

import pytest

from parser.parser import parse_source
from semantic.analyzer import analyze_source, unify_types


def check(source):
    result = analyze_source(source)
    assert not result.errors, [e.message for e in result.errors]
    return result.ast["functions"][0]


def test_function_keyword_and_local_var():
    fn = check("function f() returns r: int { var x = 1; r = x; }")
    decl = fn["body"]["statements"][0]
    assert decl["type"] == "VarDecl"
    assert decl["inferred_type"] == "int"


def test_nested_var_can_shadow_outer_var():
    fn = check("""function f() returns r: int {
        var x = 1;
        { var x: bool = true; if (x) r = 2; }
        r = x;
    }""")
    outer = fn["body"]["statements"][0]
    inner = fn["body"]["statements"][1]["statements"][0]
    assert outer["scope_id"] != inner["scope_id"]
    assert outer["inferred_type"] == "int"
    assert inner["inferred_type"] == "bool"
    assert fn["body"]["statements"][2]["value"]["inferred_type"] == "int"


def test_variable_not_visible_after_block():
    result = analyze_source("function f() returns r: int { { var x = 1; } r = x; }")
    assert len(result.errors) == 1
    assert "undeclared 'x'" in result.errors[0].message


def test_variable_cannot_be_used_before_declaration():
    result = analyze_source("function f() returns r: int { r = x; var x = 1; }")
    assert len(result.errors) == 1
    assert "undeclared 'x'" in result.errors[0].message


def test_redeclaration_in_same_scope():
    result = analyze_source("function f() returns r: int { var x = 1; var x = 2; r = x; }")
    assert [e.message for e in result.errors] == ["redeclaration of 'x'"]


@pytest.mark.parametrize("a,b,expected", [
    ("int", "int", "int"),
    ("bool", "bool", "bool"),
    ("int[]", "int[]", "int[]"),
    ("bool[]", "bool[]", "bool[]"),
    ("bool[][]", "bool[][]", "bool[][]"),
    ("int[]", "bool[]", None),
    ("int[][]", "bool[][]", None),
    ("int[][]", "int[]", None),
])
def test_recursive_type_unification(a, b, expected):
    assert unify_types(a, b) == expected


def test_array_angle_syntax_and_indexes():
    fn = check("""function f(a: array<array<bool>>, i: int, j: int)
        returns r: bool { r = a[i][j]; }""")
    expr = fn["body"]["statements"][0]["value"]
    assert fn["params"][0]["annotation"] == "bool[][]"
    assert expr["inferred_type"] == "bool"


def test_array_type_mismatch_is_semantic_error():
    result = analyze_source("""function f(a: array<int>, b: array<bool>)
        returns r: bool { r = a == b; }""")
    assert len(result.errors) == 1
    assert "matching operand types" in result.errors[0].message


def test_invalid_first_assignment_does_not_infer_type():
    result = analyze_source("""function f() returns r: int {
        var x = y;
        x = 10;
        r = x;
    }""")
    assert len(result.errors) == 1
    assert "undeclared 'y'" in result.errors[0].message
    assert result.ast["functions"][0]["body"]["statements"][0]["inferred_type"] == "int"


def test_slide_errors_positions_and_no_cascade():
    result = analyze_source("""function f() returns r: int {
  r = y;
  var x: bool = 1;
  if (x) { r = true; }
}""")
    assert [e.message for e in result.errors] == [
        "use of undeclared 'y'", "cannot assign int to bool", "cannot assign bool to int",
    ]
    assert all(e.pos["line"] in {2, 3, 4} for e in result.errors)
    result = analyze_source("function f() returns r: int {r = y + 1 + z;}")
    assert [e.message for e in result.errors] == [
        "use of undeclared 'y'", "use of undeclared 'z'",
    ]


def test_old_repo_syntax_still_parses():
    assert not parse_source("f() returns r: int uses x {x = 1; r = x;}").errors
    assert not parse_source("function f() returns r: int {var x = 1; r = x;}").errors

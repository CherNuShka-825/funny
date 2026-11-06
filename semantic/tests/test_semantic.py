"""Black-box fixture tests and white-box AST/scope tests for HW3."""

import json
from pathlib import Path

import pytest

from parser.parser import parse_source
from semantic.analyzer import analyze_ast, analyze_source
from semantic.cli import main as cli_main

FIXTURES = Path(__file__).resolve().parent
POSITIVE = sorted((FIXTURES / "positive").glob("*.funny"))
NEGATIVE = sorted((FIXTURES / "negative").glob("*.funny"))
EXPR_TYPES = {
    "Int", "Bool", "Identifier", "Unary", "Binary", "Call", "FormulaRef",
    "Quantifier", "Length", "Index", "ArrayUpdate",
}


def walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


@pytest.mark.parametrize("file", POSITIVE, ids=lambda p: p.stem)
def test_valid_program_has_typed_ast(file):
    result = analyze_source(file.read_text(encoding="utf-8"))
    assert result.errors == []
    assert result.ast is not None
    for node in walk(result.ast):
        if node.get("type") in EXPR_TYPES:
            assert node.get("inferred_type") is not None, f"untyped {node['type']} at {node['pos']} in {file}"
            if node["type"] == "Identifier":
                assert "resolved_symbol" in node


@pytest.mark.parametrize("file", NEGATIVE, ids=lambda p: p.stem)
def test_negative_diagnostics_match_expected(file):
    result = analyze_source(file.read_text(encoding="utf-8"))
    expected = json.loads((FIXTURES / "expected" / f"{file.stem}.json").read_text(encoding="utf-8"))
    assert [error.to_dict() for error in result.errors] == expected
    assert all(error.pos["line"] >= 1 and error.pos["column"] >= 1 for error in result.errors)
    assert all(error.phase == "semantic" for error in result.errors)


def function(source: str):
    result = analyze_source(source)
    assert not result.errors, [d.to_dict() for d in result.errors]
    return result.ast["functions"][0]


def test_local_inference_annotates_declaration_and_reads():
    ast = function("f(x: int) returns r: int uses tmp {tmp = x; r = tmp;}")
    local = ast["locals"][0]
    assert local["annotation"] is None
    assert local["inferred_type"] == "int"
    statements = ast["body"]["statements"]
    assert statements[0]["target"]["inferred_type"] == "int"
    assert statements[1]["value"]["inferred_type"] == "int"
    assert statements[1]["value"]["resolved_symbol"]["scope_id"] == local["scope_id"]


def test_array_inference_and_array_update():
    ast = function("f(a: int[], i: int) returns r: int[] uses tmp {tmp = a; tmp[i] = 1; r = tmp;}")
    assert ast["locals"][0]["inferred_type"] == "int[]"
    update = ast["body"]["statements"][1]
    assert update["value"]["type"] == "ArrayUpdate"
    assert update["value"]["inferred_type"] == "int[]"
    assert update["original_target"]["inferred_type"] == "int"


def test_mul_return_is_a_tuple_at_call_site():
    source = (
        "pair(x: int) returns a: int, b: int {a = x; b = x;} "
        "f(x: int) returns r: int uses first, second {first, second = pair(x); r = first;}"
    )
    result = analyze_source(source)
    assert result.errors == []
    call = result.ast["functions"][1]["body"]["statements"][0]["value"]
    assert call["inferred_type"] == "tuple(int, int)"
    assert call["callee"]["inferred_type"] == "func(int) -> (int, int)"


def test_quantifier_binder_has_independent_scope():
    ast = function("f(n: int) returns r: int ensures forall(i: int | i >= 0) {r = n;}")
    param_scope = ast["params"][0]["scope_id"]
    binder = ast["ensures"][0]["expression"]["variable"]
    assert binder["scope_id"] != param_scope
    predicate = ast["ensures"][0]["expression"]["predicate"]
    assert predicate["left"]["resolved_symbol"]["scope_id"] == binder["scope_id"]
    assert ast["body"]["statements"][0]["value"]["resolved_symbol"]["scope_id"] == param_scope


def test_uninitialized_reads_and_untouched_returns_are_allowed_by_funny():
    # Uninitialized reads have undefined *values*, not static-semantic errors.
    ok = "f(n: int) returns r: int uses tmp: int {if (n > 0) tmp = 1; r = tmp;}"
    assert analyze_source(ok).errors == []
    ok_loop = "f(n: int) returns r: int {while (n > 0) r = 1;}"
    assert analyze_source(ok_loop).errors == []


def test_uninferred_local_read_is_still_a_type_error():
    code = "f() returns r: int uses tmp {r = tmp;}"
    errors = analyze_source(code).errors
    assert any("before its type is inferred" in e.message for e in errors)


def test_first_invalid_assignment_does_not_set_inferred_type():
    code = "f(x: int, a: int[]) returns r: int uses tmp {tmp = length(x); tmp = 3; r = tmp;}"
    result = analyze_source(code)
    assert [e.message for e in result.errors] == ["length() argument: expected an array, got int"]
    assert result.ast["functions"][0]["locals"][0]["inferred_type"] == "int"


def test_scopes_are_separate_for_each_function():
    code = "f(x: int) returns r: int uses tmp {tmp = x; r = tmp;} g(x: int) returns r: int {r = tmp;}"
    errors = analyze_source(code).errors
    assert any("undeclared name 'tmp'" in e.message for e in errors)


def test_forward_and_recursive_function_calls():
    result = analyze_source(
        "first(n: int) returns r: int {r = second(n);} "
        "second(n: int) returns r: int {if (n > 0) r = second(n - 1); else r = 0;}"
    )
    assert result.errors == []


def test_non_callable_variable_shadows_function():
    result = analyze_source(
        "g(n: int) returns r: int {r = n;} "
        "f(n: int) returns r: int uses g: int {g = 1; r = g(n);}"
    )
    assert any("'g' is not a function" in e.message for e in result.errors)


def test_ast_compatibility_with_hw2_and_analyze_ast_api():
    parsed = parse_source("f(x: int) returns r: int {r = x + 1;}")
    assert parsed.errors == []
    assert analyze_ast(parsed.ast) == []
    assert parsed.ast["declarations"][0]["type"] == "Function"
    assert parsed.ast["functions"][0]["body"]["type"] == "Block"
    assert parsed.ast["functions"][0]["body"]["statements"][0]["value"]["inferred_type"] == "int"


def test_syntax_and_semantic_errors_are_both_returned():
    result = analyze_source("f() returns r: int {r = nope;} bad() returns r: int {r = ;}")
    assert any(e.phase == "syntax" for e in result.errors)
    assert any(e.phase == "semantic" and "nope" in e.message for e in result.errors)


def test_output_is_json_serializable():
    result = analyze_source("f(x: int) returns r: int uses tmp {tmp = x; r = tmp;}")
    assert json.loads(json.dumps(result.to_dict(), ensure_ascii=False))["errors"] == []


def test_cli_exit_status_stdout_stderr_and_output_file(tmp_path, capsys):
    good = tmp_path / "ok.funny"
    good.write_text("f() returns r: int {r = 1;}", encoding="utf-8")
    output = tmp_path / "annotated.json"
    assert cli_main([str(good), "-o", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["errors"] == []
    assert capsys.readouterr().out == ""
    assert cli_main(["-c", "f() returns r: int {r = noSuchVar;}"]) == 1
    err = capsys.readouterr().err
    assert "<code>:1:" in err
    assert "undeclared name 'noSuchVar'" in err
    assert cli_main([str(tmp_path / "missing.funny")]) == 2


def test_uninitialized_typed_rhs_can_infer_local_type():
    code = "f() returns r: int uses source: int, tmp {tmp = source; r = tmp;}"
    result = analyze_source(code)
    assert result.errors == []
    assert result.ast["functions"][0]["locals"][1]["inferred_type"] == "int"


def test_readonly_parameters_and_arrays():
    for source in (
        "f(x: int) returns r: int {x = 1; r = x;}",
        "f(a: int[], i: int) returns r: int[] {a[i] = 1; r = a;}",
    ):
        errors = analyze_source(source).errors
        assert len(errors) == 1
        assert "read-only parameter" in errors[0].message


def test_array_type_inference_from_first_element_write():
    ast = function("f(i: int) returns r: int uses a {a[i] = 42; r = a[i];}")
    assert ast["locals"][0]["inferred_type"] == "int[]"


def test_quantifier_name_cannot_shadow_existing_variable():
    errors = analyze_source("f(n: int) returns r: int ensures forall(n: int | n >= 0) {r = n;}").errors
    assert len(errors) == 1
    assert "redeclaration of quantifier variable 'n'" in errors[0].message

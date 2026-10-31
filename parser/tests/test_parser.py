"""Syntax and AST regression tests against the supplied official funny.ru.md."""

import json
import random
from pathlib import Path

import pytest

from parser.parser import parse_source


def ok(source: str) -> dict:
    result = parse_source(source)
    assert not result.errors, result.to_dict()["errors"]
    assert result.ast is not None
    return result.ast


def bad(source: str, expected: str):
    result = parse_source(source)
    assert result.errors, source
    assert any(expected in e.message for e in result.errors), result.to_dict()
    for e in result.errors:
        assert e.pos["line"] >= 1 and e.pos["column"] >= 1
    return result


def wrap(body: str, header: str = "f() returns r: int") -> str:
    return f"{header} {{ {body} }}"


def test_minimal_official_function():
    fn = ok("f() returns r: int { r = 1; }")["functions"][0]
    assert fn["name"] == "f"
    assert fn["params"] == []
    assert fn["returns"][0]["annotation"] == "int"
    assert fn["requires"] == [] and fn["ensures"] == [] and fn["locals"] == []


def test_contracts_and_local_variables():
    fn = ok("""sum(a: int[], n: int) requires n >= 0 returns r: int
        ensures r >= 0 uses i, j: int { r = 0; }""")["functions"][0]
    assert [x["annotation"] for x in fn["params"]] == ["int[]", "int"]
    assert fn["requires"][0]["expression"]["operator"] == ">="
    assert fn["ensures"][0]["expression"]["operator"] == ">="
    assert [x["annotation"] for x in fn["locals"]] == [None, "int"]


def test_decl_body_can_be_single_statement():
    fn = ok("id(x: int) returns r: int r = x;")["functions"][0]
    assert fn["body"]["type"] == "Assign"


def test_formulas_quantifiers_and_refs():
    program = ok("""P(x: int) => exists(k: int | k >= x);
    f(n: int) requires P(n) returns r: int { r = n; }""")
    assert [f["type"] for f in program["declarations"]] == ["Formula", "Function"]
    assert program["formulas"][0]["predicate"]["type"] == "Quantifier"
    assert program["formulas"][0]["predicate"]["quantifier"] == "exists"
    assert program["functions"][0]["requires"][0]["expression"]["type"] == "FormulaRef"


def test_if_and_while_single_statements_nested_else():
    stmts = ok(wrap("""if (r >= 0) r = 1;
        else if (r == 0) r = 2;
        else r = 3;
        while (r < 5) invariant r >= 0 r = r + 1;"""))["functions"][0]["body"]["statements"]
    assert stmts[0]["type"] == "If"
    assert stmts[0]["then"]["type"] == "Assign"
    assert stmts[0]["otherwise"]["type"] == "If"
    assert stmts[1]["body"]["type"] == "Assign"
    assert stmts[1]["invariants"][0]["expression"]["operator"] == ">="


def test_precedence_arithmetic_and_left_associativity():
    expr = ok(wrap("r = 10 - 4 - 2 * 3 + 1;"))["functions"][0]["body"]["statements"][0]["value"]
    assert expr["operator"] == "+"
    assert expr["left"]["operator"] == "-"
    assert expr["left"]["left"]["operator"] == "-"
    assert expr["left"]["right"]["operator"] == "*"


def test_precedence_condition_and_implication_associativity():
    statement = ok(wrap("if (r > 0 or r < 0 and not (r == 2) -> false -> true) r = 1;"))["functions"][0]["body"]["statements"][0]
    expr = statement["condition"]
    assert expr["operator"] == "->"
    assert expr["right"]["operator"] == "->"
    assert expr["left"]["operator"] == "or"
    assert expr["left"]["right"]["operator"] == "and"
    assert expr["left"]["right"]["right"]["operator"] == "not"


def test_arrays_calls_length_and_multi_assignment():
    ast = ok("""f(a: int[], k: int) returns r: int, t: int {
        r = length(a) + a[k];
        r, t = pair(r);
        a[k] = r;
        a[k][k] = 3;
        }""")
    stmts = ast["functions"][0]["body"]["statements"]
    assert stmts[0]["value"]["left"]["type"] == "Length"
    assert stmts[0]["value"]["right"]["type"] == "Index"
    assert stmts[1]["type"] == "MultiAssign"
    assert [x["name"] for x in stmts[1]["targets"]] == ["r", "t"]
    assert stmts[2]["value"]["type"] == "ArrayUpdate"
    assert stmts[2]["original_target"]["type"] == "Index"
    assert stmts[3]["value"]["value"]["type"] == "ArrayUpdate"


def test_ast_position_snapshot():
    expected = {
        "type": "Program", "pos": {"line": 1, "column": 1, "offset": 0},
        "declarations": [{
            "type": "Function", "pos": {"line": 1, "column": 1, "offset": 0},
            "name": "f", "params": [],
            "returns": [{"type": "Parameter", "pos": {"line": 1, "column": 13, "offset": 12},
                         "name": "r", "annotation": "int"}],
            "requires": [], "ensures": [], "locals": [],
            "body": {"type": "Block", "pos": {"line": 1, "column": 20, "offset": 19},
                     "statements": [{"type": "Assign", "pos": {"line": 1, "column": 22, "offset": 21},
                                     "target": {"type": "Identifier", "pos": {"line": 1, "column": 22, "offset": 21}, "name": "r"},
                                     "value": {"type": "Int", "pos": {"line": 1, "column": 26, "offset": 25}, "value": 5},
                                     "original_target": None}]}
        }], "functions": [], "formulas": []
    }
    expected["functions"] = [expected["declarations"][0]]
    assert ok("f() returns r: int { r = 5; }") == expected


def test_examples():
    examples = Path(__file__).resolve().parents[1] / "examples"
    assert len(list(examples.glob("*.funny"))) >= 3
    for example in examples.glob("*.funny"):
        result = parse_source(example.read_text(encoding="utf-8"))
        assert not result.errors, (example.name, result.to_dict()["errors"])
        assert json.loads(json.dumps(result.to_dict())) == result.to_dict()


@pytest.mark.parametrize("source,fragment", [
    ("", "empty input"),
    ("   // nothing\n", "empty input"),
    ("f( returns r: int {}", "expected IDENT"),
    ("f(x) returns r: int {}", "expected COLON"),
    ("f(x: string) returns r: int {}", "expected Funny type"),
    ("f() returns () {}", "expected IDENT"),
    ("f() returns r: int[] { r = 3;", "expected RBRACE"),
    (wrap("r = (2 + 3;"), "expected RPAREN"),
    (wrap("r = ;"), "expected expression"),
    (wrap("r := 2;"), "expected ASSIGN"),
    (wrap("r == 3;"), "expected ASSIGN"),
    (wrap("r = 2 s = 3;"), "expected SEMICOLON"),
    (wrap("r = [1, 2];"), "expected expression"),
    (wrap("assert 3;"), "expected predicate"),
    (wrap("if (r + 1) r = 2;"), "expected boolean condition"),
    (wrap("r = 02;"), "leading zero"),
    ("f() requires returns r: int {}", "expected expression"),
    ("f() returns r: int ensures {r = 1;}", "expected expression"),
    ("f() returns r: int { r, t = 2; }", "multiple assignment requires a function call"),
    ("f() returns r: int { r = foo(); } extra", "expected LPAREN"),
    ("f() returns r: int { a_1 = 2; }", "invalid Funny identifier"),
    ("f() returns r: int { assert true -> false; }", "allowed in conditions, not predicates"),
])
def test_reject_invalid_syntax(source: str, fragment: str):
    bad(source, fragment)


def test_recover_statements_without_hanging():
    result = bad(wrap("r = 1;\nr = ;\nr = 3;\nassert true;"), "expected expression")
    assert result.ast is not None
    statements = result.ast["functions"][0]["body"]["statements"]
    assert [s["type"] for s in statements] == ["Assign", "Assign", "Assert"]


def test_recover_missing_semicolon():
    result = bad(wrap("r = 1\nr = 2;\nr = 3;"), "expected SEMICOLON")
    assert result.ast is not None
    assert len(result.ast["functions"][0]["body"]["statements"]) == 2


def test_recover_next_declaration():
    result = bad("broken( returns r: int {} good(x: int) returns y: int { y = x; }", "expected IDENT")
    assert result.ast is not None
    assert [fn["name"] for fn in result.ast["functions"]] == ["good"]


def test_lexical_error_with_coordinates():
    result = bad("f() returns r: int {\r\n  r = 1;\r\n  @\r\n}", "unexpected character")
    assert result.errors[0].pos["line"] == 3
    assert result.errors[0].pos["column"] == 3
    assert result.ast is None


def test_random_invalid_inputs_terminate():
    rng = random.Random(123)
    alphabet = "()[]{};,=+/- 0xifwhile"
    for _ in range(300):
        source = "".join(rng.choices(alphabet, k=rng.randrange(1, 100)))
        result = parse_source(source)
        assert result.ast is not None or result.errors


def test_bool_declarations_expressions_and_array_comparison_extension():
    src = ("eq(a: bool[], b: bool[], flag: bool) returns r: bool "
           "uses temp: bool {temp = a == b; if (flag and temp) r = true; else r = false;}")
    parsed = parse_source(src)
    assert not parsed.errors, parsed.errors
    fn = parsed.ast["functions"][0]
    assert [p["annotation"] for p in fn["params"]] == ["bool[]", "bool[]", "bool"]
    assert fn["returns"][0]["annotation"] == "bool"
    assert fn["body"]["statements"][0]["value"]["operator"] == "=="


def test_bool_condition_identifier_is_accepted_by_parser_for_semantics():
    parsed = parse_source("f(flag: bool) returns r: int { if (flag) r = 1; else r = 2; }")
    assert not parsed.errors
    parsed = parse_source("f(n: int) returns r: int { if (n) r = 1; }")
    assert not parsed.errors  # semantic layer rejects non-bool condition

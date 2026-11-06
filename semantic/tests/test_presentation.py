"""22 примера из презентации HW3: 10 позитивных и 12 негативных."""
import json
from pathlib import Path

import pytest

from semantic.analyzer import analyze_source

HERE = Path(__file__).resolve().parent / "presentation"
POS_NAMES = {
    "pos_types_ok", "pos_bool", "pos_call", "pos_array", "pos_nested",
    "pos_shadowing", "pos_while", "pos_requires_ensures",
    "pos_mutual_recursion", "pos_var_infer",
}
NEG_NAMES = {
    "neg_undeclared", "neg_redecl", "neg_type_mismatch", "neg_cond_type",
    "neg_while_cond", "neg_wrong_argc", "neg_wrong_arg_type",
    "neg_unknown_func", "neg_array_index", "neg_not_array",
    "neg_multiple_errors", "neg_no_cascade",
}


def test_presentation_cases_are_complete():
    assert {f.stem for f in (HERE / "positive").glob("*.funny")} == POS_NAMES
    assert {f.stem for f in (HERE / "negative").glob("*.funny")} == NEG_NAMES
    assert {f.stem for f in (HERE / "expected").glob("pos_*.json")} == POS_NAMES
    assert {f.stem for f in (HERE / "expected").glob("neg_*.err")} == NEG_NAMES


@pytest.mark.parametrize("name", sorted(POS_NAMES))
def test_slide25_positive_annotated_ast_snapshot(name):
    result = analyze_source((HERE / "positive" / f"{name}.funny").read_text(encoding="utf-8"))
    assert result.errors == [], [e.to_dict() for e in result.errors]
    expected = json.loads((HERE / "expected" / f"{name}.json").read_text(encoding="utf-8"))
    assert result.ast == expected


@pytest.mark.parametrize("name", sorted(NEG_NAMES))
def test_slide26_negative_diagnostic_snapshot(name):
    result = analyze_source((HERE / "negative" / f"{name}.funny").read_text(encoding="utf-8"))
    assert result.errors
    messages = "\n".join(
        f"error: {e.message} at {e.pos['line']}:{e.pos['column']} [{e.phase}]"
        for e in result.errors
    ) + "\n"
    assert messages == (HERE / "expected" / f"{name}.err").read_text(encoding="utf-8")
    assert all(e.pos["line"] > 0 and e.pos["column"] > 0 for e in result.errors)


def test_multiple_errors_no_early_exit_and_no_cascade():
    for name, count in (("neg_multiple_errors", 3), ("neg_no_cascade", 2)):
        text = (HERE / "negative" / f"{name}.funny").read_text(encoding="utf-8")
        errors = analyze_source(text).errors
        assert len(errors) == count
        assert all(e.phase == "semantic" for e in errors)


def test_invalid_integer_conditions_are_semantic_errors_in_extended_funny():
    # Неверный тип условия должен находить именно HW3.
    for name in ("neg_cond_type", "neg_while_cond"):
        text = (HERE / "negative" / f"{name}.funny").read_text(encoding="utf-8")
        errors = analyze_source(text).errors
        assert len(errors) == 1
        assert errors[0].phase == "semantic"
        assert "condition must be bool, got int" in errors[0].message

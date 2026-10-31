"""Whole-result snapshot tests: positive AST and negative positional errors."""

import json
from pathlib import Path

import pytest
from parser.parser import parse_source

TESTS = Path(__file__).resolve().parent
CASES = sorted(TESTS.glob("pos_*.funny")) + sorted(TESTS.glob("neg_*.funny"))


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_result_matches_expected_snapshot(path: Path) -> None:
    expected_path = TESTS / "expected" / f"{path.stem}.json"
    assert expected_path.is_file(), f"missing snapshot: {expected_path}"
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    actual = parse_source(path.read_text(encoding="utf-8")).to_dict()
    assert actual == expected
    if path.name.startswith("pos_"):
        assert not actual["errors"]
        assert actual["ast"] is not None
    else:
        assert actual["errors"]
        assert all(error["pos"]["line"] >= 1 for error in actual["errors"])

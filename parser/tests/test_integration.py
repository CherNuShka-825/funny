"""Lexer, DFA and CLI integration using actual Funny syntax."""
import json
import subprocess
import sys

import pytest

from lexer.automata import build_minimized_dfa
from lexer.lexer import LexError, lex, lex_with_positions
from parser.parser import parse_source


@pytest.fixture(scope="module")
def dfa():
    return build_minimized_dfa()[1]


def test_official_keywords_and_symbols(dfa):
    assert lex("uses forall exists -> => | usesx", dfa) == [
        ("USES", "uses"), ("FORALL", "forall"), ("EXISTS", "exists"),
        ("ARROW", "->"), ("FATARROW", "=>"), ("BAR", "|"), ("IDENT", "usesx")]


def test_positions_and_comments(dfa):
    tokens = lex_with_positions("x = 2; // hi\r\ny = 3;", dfa)
    assert [(t.kind, t.line, t.column) for t in tokens] == [
        ("IDENT", 1, 1), ("ASSIGN", 1, 3), ("INT", 1, 5), ("SEMICOLON", 1, 6),
        ("IDENT", 2, 1), ("ASSIGN", 2, 3), ("INT", 2, 5), ("SEMICOLON", 2, 6),
        ("EOF", 2, 7)]


@pytest.mark.parametrize("source", ["00", "01", "0002", "@", "π"])
def test_lexical_errors(dfa, source):
    with pytest.raises(LexError):
        lex_with_positions(source, dfa)


def test_parser_uses_saved_dfa():
    result = parse_source("P(x: int) => x >= 0;")
    assert result.ast is not None and not result.errors
    assert result.ast["formulas"][0]["name"] == "P"


def test_cli_file_and_inline_and_error(tmp_path):
    path = tmp_path / "valid.funny"
    output = tmp_path / "tree.json"
    source = "f(x: int) returns r: int { r = x + 1; }"
    path.write_text(source, encoding="utf-8")
    result = subprocess.run([sys.executable, "-m", "parser.cli", str(path), "-o", str(output)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0 and result.stderr == ""
    assert json.loads(output.read_text(encoding="utf-8"))["ast"]["functions"][0]["name"] == "f"
    direct = subprocess.run([sys.executable, "-m", "parser.cli", "-c", source],
                            capture_output=True, text=True, check=False)
    assert direct.returncode == 0 and json.loads(direct.stdout)["errors"] == []
    direct_bad = subprocess.run([sys.executable, "-m", "parser.cli", "-c", "f() returns r: int {\n r = ;\n}"],
                                capture_output=True, text=True, check=False)
    assert direct_bad.returncode == 1 and "<code>:2:6:" in direct_bad.stderr
    assert json.loads(direct_bad.stdout)["errors"]


def test_cli_requires_one_input():
    cli = [sys.executable, "-m", "parser.cli"]
    no_input = subprocess.run(cli, capture_output=True, text=True, check=False)
    assert no_input.returncode == 2
    both = subprocess.run([*cli, "a.funny", "--code", "f() returns r: int {}"],
                          capture_output=True, text=True, check=False)
    assert both.returncode == 2

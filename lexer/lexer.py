from dataclasses import dataclass
from typing import Any

from .automata import DFA


@dataclass(frozen=True)
class Token:
    kind: str
    lexeme: str
    line: int
    column: int
    offset: int

    @property
    def pos(self) -> dict[str, int]:
        return {"line": self.line, "column": self.column, "offset": self.offset}


class LexError(ValueError):
    def __init__(self, message: str, line: int, column: int, offset: int):
        super().__init__(f"{line}:{column}: {message}")
        self.message = message
        self.line = line
        self.column = column
        self.offset = offset

    @property
    def pos(self) -> dict[str, int]:
        return {"line": self.line, "column": self.column, "offset": self.offset}


def advance_position(chunk: str, line: int, col: int) -> tuple[int, int]:
    i = 0
    while i < len(chunk):
        if chunk[i] == "\r":
            line += 1
            col = 1
            if i + 1 < len(chunk) and chunk[i + 1] == "\n":
                i += 1
        elif chunk[i] == "\n":
            line += 1
            col = 1
        else:
            col += 1
        i += 1
    return line, col


def lex_with_positions(text: str, dfa: DFA) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    line, col = 1, 1

    while pos < len(text):
        state = dfa["start"]
        i = pos
        last_accept: tuple[int, dict[str, Any]] | None = None
        while i < len(text):
            code = ord(text[i])
            state = (dfa["trap"] if code >= 128
                     else dfa["transitions"][state][code])
            if state == dfa["trap"]:
                break
            i += 1
            if state in dfa["accepting"]:
                last_accept = (i, dfa["accepting"][state])

        if last_accept is None:
            raise LexError(f"unexpected character {text[pos]!r}", line, col, pos)

        end, info = last_accept
        word = text[pos:end]
        if info["name"] == "INT" and word.startswith("0") and (
            len(word) > 1 or (end < len(text) and "0" <= text[end] <= "9")
        ):
            raise LexError("integer with leading zero", line, col, pos)
        if not info["skip"]:
            tokens.append(Token(info["name"], word, line, col, pos))

        line, col = advance_position(word, line, col)
        pos = end

    tokens.append(Token("EOF", "", line, col, pos))
    return tokens


def lex(text: str, dfa: DFA) -> list[tuple[str, str]]:
    return [(t.kind, t.lexeme) for t in lex_with_positions(text, dfa)
            if t.kind != "EOF"]

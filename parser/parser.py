from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, NoReturn

from lexer.automata import build_minimized_dfa
from lexer.lexer import LexError, Token, lex_with_positions

from .ast_nodes import AST, node


@dataclass(frozen=True)
class Diagnostic:
    message: str
    pos: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {"message": self.message, "pos": self.pos}


@dataclass
class ParseResult:
    ast: AST | None
    errors: list[Diagnostic]

    def to_dict(self) -> dict[str, Any]:
        return {"ast": self.ast, "errors": [error.to_dict() for error in self.errors]}


class ParseError(Exception):
    def __init__(self, token: Token, message: str):
        super().__init__(message)
        self.token = token
        self.message = message


class Parser:
    STMT_START = frozenset({"IDENT", "IF", "WHILE", "ASSERT", "ASSUME", "LBRACE"})
    SYNC = frozenset({"SEMICOLON", "RBRACE", "EOF"})
    COMPARE = {"EQ": "==", "NE": "!=", "LT": "<", "LE": "<=", "GT": ">", "GE": ">="}
    ARITH = frozenset({"+", "-", "*", "/"})

    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.i = 0
        self.errors: list[Diagnostic] = []

    @property
    def cur(self) -> Token:
        return self.tokens[self.i]

    def at(self, *kinds: str) -> bool:
        return self.cur.kind in kinds

    def take(self) -> Token:
        token = self.cur
        if not self.at("EOF"):
            self.i += 1
        return token

    def match(self, kind: str) -> Token | None:
        return self.take() if self.at(kind) else None

    def expect(self, kind: str) -> Token:
        if self.at(kind):
            return self.take()
        found = (
            "end of input"
            if self.at("EOF")
            else f"{self.cur.lexeme!r} ({self.cur.kind})"
        )
        self.fail(f"expected {kind}, found {found}")

    def fail(self, message: str) -> NoReturn:
        raise ParseError(self.cur, message)

    def report(self, error: ParseError) -> None:
        self.errors.append(Diagnostic(error.message, error.token.pos))

    def expect_name(self) -> Token:
        token = self.expect("IDENT")
        if (
            not token.lexeme.isascii()
            or not token.lexeme[0].isalpha()
            or not token.lexeme.isalnum()
        ):
            raise ParseError(
                token,
                f"invalid Funny identifier {token.lexeme!r}: only letters and digits allowed",
            )
        return token

    def is_decl_start(self, i: int | None = None) -> bool:
        if i is None:
            i = self.i
        ts = self.tokens
        if i < len(ts) and ts[i].kind == "FUNCTION":
            i += 1
        if i + 2 >= len(ts) or ts[i].kind != "IDENT" or ts[i + 1].kind != "LPAREN":
            return False
        depth = 0
        for j in range(i + 1, len(ts)):
            if ts[j].kind == "LPAREN":
                depth += 1
            elif ts[j].kind == "RPAREN":
                depth -= 1
                if depth == 0:
                    return j + 1 < len(ts) and ts[j + 1].kind in {
                        "RETURNS",
                        "REQUIRES",
                        "FATARROW",
                    }
            elif ts[j].kind in {"LBRACE", "SEMICOLON", "EOF"}:
                break
        return False

    def skip_statement_error(self, start: int) -> None:
        if self.i == start and not self.at("EOF", "RBRACE"):
            self.take()
        while not self.at(*self.SYNC) and not self.at(*self.STMT_START):
            self.take()
        if self.at("SEMICOLON"):
            self.take()

    def skip_declaration_error(self, start: int) -> None:
        if self.i == start and not self.at("EOF"):
            self.take()
        depth = 0
        while not self.at("EOF"):
            if depth == 0 and self.is_decl_start():
                return
            if self.at("LBRACE"):
                depth += 1
            elif self.at("RBRACE") and depth:
                depth -= 1
            self.take()

    def parse_program(self) -> AST:
        begin = self.cur.pos
        declarations: list[AST] = []
        functions: list[AST] = []
        formulas: list[AST] = []
        if self.at("EOF"):
            self.errors.append(
                Diagnostic(
                    "empty input: expected function or formula declaration", begin
                )
            )
        while not self.at("EOF"):
            start = self.i
            try:
                declaration = self.parse_declaration()
                declarations.append(declaration)
                if declaration["type"] == "Function":
                    functions.append(declaration)
                else:
                    formulas.append(declaration)
            except ParseError as error:
                self.report(error)
                self.skip_declaration_error(start)
            if self.i == start and not self.at("EOF"):
                self.take()
        return node(
            "Program",
            begin,
            declarations=declarations,
            functions=functions,
            formulas=formulas,
        )

    def parse_declaration(self) -> AST:
        slide_syntax = self.match("FUNCTION") is not None
        name = self.expect_name()
        self.expect("LPAREN")
        params = self.parse_formals("RPAREN", required=False, mandatory_type=not slide_syntax)
        if slide_syntax:
            for param in params:
                if param["annotation"] is None:
                    param["annotation"] = "int"
                    param["implicit_type"] = True
        self.expect("RPAREN")
        if self.match("FATARROW"):
            predicate = self.parse_predicate()
            self.expect("SEMICOLON")
            formula = node(
                "Formula", name.pos, name=name.lexeme,
                params=params, predicate=predicate,
            )
            if slide_syntax:
                formula["syntax"] = "slides"
            return formula

        requires: list[AST] = []
        ensures: list[AST] = []
        if self.at("REQUIRES"):
            t = self.take()
            requires.append(node("Contract", t.pos, expression=self.parse_predicate()))
        self.expect("RETURNS")
        returns = self.parse_formals("ENSURES", required=True, mandatory_type=not slide_syntax)
        if slide_syntax and any(p["name"] in {"int", "bool", "array"} for p in returns):
            self.fail("expected named result after returns, not a type")
        if slide_syntax:
            for result in returns:
                if result["annotation"] is None:
                    result["annotation"] = "int"
                    result["implicit_type"] = True
        if self.at("ENSURES"):
            t = self.take()
            ensures.append(node("Contract", t.pos, expression=self.parse_predicate()))
        locals_: list[AST] = []
        if self.match("USES"):
            locals_ = self.parse_local_list()
        body = self.parse_stmt()
        function = node(
            "Function", name.pos, name=name.lexeme, params=params,
            returns=returns, requires=requires, ensures=ensures,
            locals=locals_, body=body,
        )
        if slide_syntax:
            function["syntax"] = "slides"
        return function

    def parse_type(self) -> str:
        token = self.expect("IDENT")
        if token.lexeme == "array":
            self.expect("LT")
            element = self.parse_type()
            self.expect("GT")
            result = element + "[]"
        elif token.lexeme in {"int", "bool"}:
            result = token.lexeme
        else:
            raise ParseError(token, "expected Funny type int, bool or array<T>")
        while self.match("LBRACKET"):
            self.expect("RBRACKET")
            result += "[]"
        return result

    def parse_formal(self, mandatory_type: bool = True) -> AST:
        name = self.expect_name()
        if mandatory_type:
            self.expect("COLON")
            annotation = self.parse_type()
        else:
            annotation = self.parse_type() if self.match("COLON") else None
        return node("Parameter", name.pos, name=name.lexeme, annotation=annotation)

    def parse_formals(self, terminator: str, required: bool,
                      mandatory_type: bool = True) -> list[AST]:
        if not required and self.at(terminator):
            return []
        formals = [self.parse_formal(mandatory_type)]
        while self.match("COMMA"):
            formals.append(self.parse_formal(mandatory_type))
        return formals

    def parse_local_list(self) -> list[AST]:
        result = [self.parse_formal(mandatory_type=False)]
        while self.match("COMMA"):
            result.append(self.parse_formal(mandatory_type=False))
        return result

    def parse_block(self) -> AST:
        brace = self.expect("LBRACE")
        statements: list[AST] = []
        while not self.at("RBRACE", "EOF"):
            if self.is_decl_start():
                self.fail("expected RBRACE before next function/formula declaration")
            start = self.i
            try:
                statements.append(self.parse_stmt())
            except ParseError as error:
                self.report(error)
                self.skip_statement_error(start)
            if self.i == start and not self.at("RBRACE", "EOF"):
                self.take()
        self.expect("RBRACE")
        return node("Block", brace.pos, statements=statements)

    def parse_stmt(self) -> AST:
        if self.at("IDENT") and self.cur.lexeme in {"var", "let"}:
            keyword = self.take()
            variable = self.parse_formal(mandatory_type=False)
            self.expect("ASSIGN")
            value = self.parse_expr()
            self.expect("SEMICOLON")
            return node(
                "VarDecl", keyword.pos,
                name=variable["name"], annotation=variable["annotation"],
                declaration_pos=variable["pos"], value=value,
            )
        if self.at("IDENT") and self.cur.lexeme == "return":
            keyword = self.take()
            values = [self.parse_expr()]
            while self.match("COMMA"):
                values.append(self.parse_expr())
            self.expect("SEMICOLON")
            return node("Return", keyword.pos, values=values)
        if self.at("LBRACE"):
            return self.parse_block()
        if self.at("IF"):
            token = self.take()
            self.expect("LPAREN")
            condition = self.parse_condition()
            self.expect("RPAREN")
            then = self.parse_stmt()
            otherwise = self.parse_stmt() if self.match("ELSE") else None
            return node(
                "If", token.pos, condition=condition, then=then, otherwise=otherwise
            )
        if self.at("WHILE"):
            token = self.take()
            self.expect("LPAREN")
            condition = self.parse_condition()
            self.expect("RPAREN")
            invariants: list[AST] = []
            if self.at("INVARIANT"):
                t = self.take()
                invariants.append(
                    node("Invariant", t.pos, expression=self.parse_predicate())
                )
            body = self.parse_stmt()
            return node(
                "While",
                token.pos,
                condition=condition,
                invariants=invariants,
                body=body,
            )
        if self.at("ASSERT", "ASSUME"):
            token = self.take()
            expression = self.parse_predicate()
            self.expect("SEMICOLON")
            return node(
                "Assert" if token.kind == "ASSERT" else "Assume",
                token.pos,
                expression=expression,
            )

        target = self.parse_lvalue()
        targets = [target]
        while self.match("COMMA"):
            targets.append(
                node("Identifier", self.cur.pos, name=self.expect_name().lexeme)
            )
        self.expect("ASSIGN")
        value = self.parse_expr()
        self.expect("SEMICOLON")
        if len(targets) > 1:
            if any(item["type"] != "Identifier" for item in targets):
                self.fail("multiple assignment requires variable names as targets")
            if value["type"] != "Call":
                self.fail("multiple assignment requires a function call on the right")
            return node("MultiAssign", target["pos"], targets=targets, value=value)
        return self.desugar_assignment(target, value)

    def parse_lvalue(self) -> AST:
        name = self.expect_name()
        result = node("Identifier", name.pos, name=name.lexeme)
        while self.match("LBRACKET"):
            index = self.parse_expr()
            self.expect("RBRACKET")
            result = node("Index", result["pos"], array=result, index=index)
        return result

    @staticmethod
    def desugar_assignment(target: AST, value: AST) -> AST:
        original = target
        indices: list[AST] = []
        while target["type"] == "Index":
            indices.append(target["index"])
            target = target["array"]
        indices.reverse()
        rhs = value
        for depth in range(len(indices) - 1, -1, -1):
            arr = target
            for idx in indices[:depth]:
                arr = node("Index", arr["pos"], array=arr, index=idx)
            rhs = node(
                "ArrayUpdate",
                original["pos"],
                array=arr,
                index=indices[depth],
                value=rhs,
            )
        return node(
            "Assign",
            original["pos"],
            target=target,
            value=rhs,
            original_target=original if indices else None,
        )

    def parse_expr(self) -> AST:
        expr = self.parse_implication(False)
        if not self.is_value(expr):
            self.fail("expected value expression")
        return expr

    def is_value(self, expr: AST) -> bool:
        kind = expr["type"]
        if kind in {"Int", "Bool", "Identifier"}:
            return True
        if kind == "Length":
            return self.is_value(expr["array"])
        if kind == "Index":
            return self.is_value(expr["array"]) and self.is_value(expr["index"])
        if kind == "Call":
            return expr["callee"]["type"] == "Identifier" and all(
                self.is_value(arg) for arg in expr["args"]
            )
        if kind == "Unary":
            return (expr["operator"] in {"-", "not"}
                    and self.is_value(expr["expression"]))
        if kind == "Binary":
            return (expr["operator"] in self.ARITH | set(self.COMPARE.values()) | {"and", "or", "->"}
                    and self.is_value(expr["left"])
                    and self.is_value(expr["right"]))
        return False

    def parse_condition(self) -> AST:
        result = self.parse_implication(False)
        if not self.is_boolean(result, False):
            self.fail("expected boolean condition")
        return result

    def parse_predicate(self) -> AST:
        result = self.parse_implication(True)
        if not self.is_boolean(result, True):
            self.fail("expected predicate")
        return self.convert_formula_calls(result)

    def convert_formula_calls(self, expr: AST) -> AST:
        if expr["type"] == "Call":
            return node(
                "FormulaRef",
                expr["pos"],
                name=expr["callee"]["name"],
                args=expr["args"],
            )
        if expr["type"] == "Unary" and expr["operator"] == "not":
            expr["expression"] = self.convert_formula_calls(expr["expression"])
        if expr["type"] == "Binary" and expr["operator"] in {"and", "or", "->"}:
            expr["left"] = self.convert_formula_calls(expr["left"])
            expr["right"] = self.convert_formula_calls(expr["right"])
        if expr["type"] == "Quantifier":
            expr["predicate"] = self.convert_formula_calls(expr["predicate"])
        return expr

    def is_boolean(self, expr: AST, allow_predicate: bool) -> bool:
        kind = expr["type"]
        if kind in {"Bool", "Identifier", "Index"}:
            return True
        if kind == "Call":
            return (expr["callee"]["type"] == "Identifier"
                    and all(self.is_value(a) for a in expr["args"]))
        if kind == "Binary":
            op = expr["operator"]
            if op in self.COMPARE.values():
                return self.is_value(expr["left"]) and self.is_value(expr["right"])
            if op in {"and", "or", "->"}:
                return self.is_boolean(
                    expr["left"], allow_predicate
                ) and self.is_boolean(expr["right"], allow_predicate)
        if kind == "Unary" and expr["operator"] == "not":
            return self.is_boolean(expr["expression"], allow_predicate)
        if allow_predicate:
            if kind == "Call":
                return expr["callee"]["type"] == "Identifier" and all(
                    self.is_value(x) for x in expr["args"]
                )
            if kind == "Quantifier":
                return self.is_boolean(expr["predicate"], True)
        return False

    def parse_implication(self, pred: bool) -> AST:
        left = self.parse_or(pred)
        if self.at("ARROW"):
            if pred:
                self.fail("implication -> is allowed in conditions, not predicates")
            self.take()
            right = self.parse_implication(pred)
            return node("Binary", left["pos"], operator="->", left=left, right=right)
        return left

    def parse_or(self, pred: bool) -> AST:
        return self.parse_tier(lambda: self.parse_and(pred), {"OR": "or"})

    def parse_and(self, pred: bool) -> AST:
        return self.parse_tier(lambda: self.parse_not(pred), {"AND": "and"})

    def parse_not(self, pred: bool) -> AST:
        if self.at("NOT"):
            t = self.take()
            return node("Unary", t.pos, operator="not", expression=self.parse_not(pred))
        if pred and self.at("FORALL", "EXISTS"):
            t = self.take()
            self.expect("LPAREN")
            binder = self.parse_formal()
            self.expect("BAR")
            expression = self.parse_predicate()
            self.expect("RPAREN")
            return node(
                "Quantifier",
                t.pos,
                quantifier=t.lexeme,
                variable=binder,
                predicate=expression,
            )
        return self.parse_comparison(pred)

    def parse_comparison(self, pred: bool) -> AST:
        left = self.parse_add(pred)
        if self.cur.kind in self.COMPARE:
            op = self.take()
            right = self.parse_add(pred)
            return node(
                "Binary",
                left["pos"],
                operator=self.COMPARE[op.kind],
                left=left,
                right=right,
            )
        return left

    def parse_add(self, pred: bool = False) -> AST:
        return self.parse_tier(
            lambda: self.parse_mul(pred), {"PLUS": "+", "MINUS": "-"}
        )

    def parse_mul(self, pred: bool = False) -> AST:
        return self.parse_tier(
            lambda: self.parse_unary(pred), {"STAR": "*", "SLASH": "/"}
        )

    def parse_tier(self, higher: Callable[[], AST], operators: dict[str, str]) -> AST:
        expr = higher()
        while self.cur.kind in operators:
            operator = self.take()
            rhs = higher()
            expr = node(
                "Binary",
                expr["pos"],
                operator=operators[operator.kind],
                left=expr,
                right=rhs,
            )
        return expr

    def parse_unary(self, pred: bool) -> AST:
        if self.at("MINUS"):
            t = self.take()
            return node("Unary", t.pos, operator="-", expression=self.parse_unary(pred))
        return self.parse_postfix(pred)

    def parse_postfix(self, pred: bool) -> AST:
        expr = self.parse_atom(pred)
        while self.at("LPAREN", "LBRACKET"):
            if self.at("LPAREN"):
                if expr["type"] != "Identifier":
                    self.fail("function call requires a name")
                self.take()
                args = self.parse_args("RPAREN")
                self.expect("RPAREN")
                expr = node("Call", expr["pos"], callee=expr, args=args)
            else:
                if expr["type"] not in {"Identifier", "Index"}:
                    self.fail("array indexing requires an identifier or array element")
                self.take()
                index = self.parse_expr()
                self.expect("RBRACKET")
                expr = node("Index", expr["pos"], array=expr, index=index)
        return expr

    def parse_args(self, terminator: str) -> list[AST]:
        if self.at(terminator):
            return []
        args = [self.parse_expr()]
        while self.match("COMMA"):
            args.append(self.parse_expr())
        return args

    def parse_atom(self, pred: bool) -> AST:
        if self.at("INT"):
            t = self.take()
            return node("Int", t.pos, value=int(t.lexeme))
        if self.at("TRUE", "FALSE"):
            t = self.take()
            return node("Bool", t.pos, value=t.kind == "TRUE")
        if self.at("IDENT"):
            t = self.expect_name()
            return node("Identifier", t.pos, name=t.lexeme)
        if self.at("LENGTH"):
            t = self.take()
            self.expect("LPAREN")
            arr = self.parse_expr()
            self.expect("RPAREN")
            return node("Length", t.pos, array=arr)
        if self.at("LPAREN"):
            self.take()
            result = self.parse_implication(pred)
            self.expect("RPAREN")
            return result
        self.fail(f"expected expression, found {self.cur.lexeme!r} ({self.cur.kind})")


@lru_cache(maxsize=1)
def load_dfa() -> dict:
    return build_minimized_dfa()[1]


def parse_source(text: str, dfa: dict | None = None) -> ParseResult:
    if dfa is None:
        dfa = load_dfa()
    try:
        tokens = lex_with_positions(text, dfa)
    except LexError as error:
        return ParseResult(None, [Diagnostic(error.message, error.pos)])
    parser = Parser(tokens)
    ast = parser.parse_program()
    return ParseResult(ast, parser.errors)

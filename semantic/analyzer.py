from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from parser.ast_nodes import AST
from parser.parser import parse_source

ERROR = "<error>"
SCALAR_TYPES = frozenset({"int", "bool"})


def is_value_type(typ: str) -> bool:
    if typ in SCALAR_TYPES:
        return True
    return typ.endswith("[]") and is_value_type(typ[:-2])


def array_element_type(typ: str) -> str | None:
    return typ[:-2] if typ.endswith("[]") and is_value_type(typ[:-2]) else None


def unify_types(left: str, right: str) -> str | None:
    if left in SCALAR_TYPES and right in SCALAR_TYPES:
        return left if left == right else None
    a, b = array_element_type(left), array_element_type(right)
    if a is not None and b is not None:
        element = unify_types(a, b)
        return element + "[]" if element is not None else None
    return None

@dataclass
class TypeVar:

    bound: str | None = None


@dataclass(frozen=True)
class Signature:
    kind: str
    params: tuple[str, ...]
    results: tuple[str, ...]

    def format(self) -> str:
        returns = ", ".join(self.results)
        return f"func({', '.join(self.params)}) -> ({returns})"

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "params": list(self.params), "returns": list(self.results)}


@dataclass(eq=False)
class Symbol:
    name: str
    kind: str
    type: str | TypeVar
    pos: dict[str, int]
    scope_id: int
    declaration: AST
    signature: Signature | None = None

    def current_type(self) -> str | None:
        if isinstance(self.type, TypeVar):
            return self.type.bound
        return self.type


@dataclass
class Scope:
    id: int
    parent: Scope | None = None
    symbols: dict[str, Symbol] = field(default_factory=dict)

    def lookup(self, name: str) -> Symbol | None:
        current: Scope | None = self
        while current is not None:
            if name in current.symbols:
                return current.symbols[name]
            current = current.parent
        return None


@dataclass(frozen=True)
class SemanticDiagnostic:
    message: str
    pos: dict[str, int]
    phase: str = "semantic"

    def to_dict(self) -> dict[str, Any]:
        return {"phase": self.phase, "message": self.message, "pos": self.pos}


@dataclass
class SemanticResult:
    ast: AST | None
    errors: list[SemanticDiagnostic]

    def to_dict(self) -> dict[str, Any]:
        return {"ast": self.ast, "errors": [item.to_dict() for item in self.errors]}


class Analyzer:
    def __init__(self, ast: AST):
        self.ast = ast
        self.errors: list[SemanticDiagnostic] = []
        self._next_scope_id = 0
        self.global_scope = self.new_scope()
        self.references: list[tuple[AST, Symbol]] = []
        self.original_targets: list[AST] = []
        self.block_locals: list[Symbol] = []
        self.current_return_types: list[str] = []
        self.slides = any(
            decl.get("syntax") == "slides"
            for decl in ast.get("declarations", [])
        )

    def new_scope(self, parent: Scope | None = None) -> Scope:
        scope = Scope(self._next_scope_id, parent)
        self._next_scope_id += 1
        return scope

    def error(self, ast: AST, message: str) -> None:
        self.errors.append(SemanticDiagnostic(message, ast["pos"].copy()))

    def declare(
        self, scope: Scope, ast: AST, kind: str,
        *, signature: Signature | None = None,
    ) -> Symbol | None:
        name = ast["name"]
        old = scope.symbols.get(name)
        if old is not None:
            p = old.pos
            self.error(
                ast,
                (f"redeclaration of '{name}'" if self.slides else
                 f"duplicate declaration of '{name}' (previous declaration at "
                 f"{p['line']}:{p['column']})"),
            )
            return None
        annotation = ast.get("annotation")
        if signature is not None:
            typ: str | TypeVar = signature.format()
        elif annotation is None and kind == "local":
            typ = TypeVar()
        else:
            typ = annotation if isinstance(annotation, str) and is_value_type(annotation) else ERROR
            if typ == ERROR:
                self.error(ast, f"unsupported type {annotation!r} for '{name}'")
        symbol = Symbol(name, kind, typ, ast["pos"].copy(), scope.id, ast, signature)
        scope.symbols[name] = symbol
        if signature is None:
            ast["inferred_type"] = symbol.current_type() if typ != ERROR else None
        else:
            ast["inferred_type"] = signature.format()
            ast["signature"] = signature.to_dict()
        ast["scope_id"] = scope.id
        ast["symbol_kind"] = kind
        return symbol

    @staticmethod
    def _signature(decl: AST) -> Signature:
        if decl["type"] == "Formula":
            return Signature("formula", tuple(p["annotation"] for p in decl["params"]), ("bool",))
        return Signature(
            "function", tuple(p["annotation"] for p in decl["params"]),
            tuple(p["annotation"] for p in decl["returns"]),
        )

    def run(self) -> None:
        for decl in self.ast.get("declarations", []):
            sig = self._signature(decl)
            self.declare(self.global_scope, decl, sig.kind, signature=sig)
        for decl in self.ast.get("declarations", []):
            if decl["type"] == "Formula":
                self.check_formula(decl)
            elif decl["type"] == "Function":
                self.check_function(decl)
        for node, sym in self.references:
            value = sym.current_type()
            node["inferred_type"] = value if value != ERROR else None
            node["resolved_symbol"] = {
                "name": sym.name, "kind": sym.kind, "scope_id": sym.scope_id,
            }
        for target in self.original_targets:
            self.annotate_original_target(target)

    def check_formula(self, decl: AST) -> None:
        scope = self.new_scope(self.global_scope)
        initialized: set[Symbol] = set()
        for param in decl["params"]:
            sym = self.declare(scope, param, "parameter")
            if sym:
                initialized.add(sym)
        result = self.expr(decl["predicate"], scope, initialized)
        self.require(result, "bool", decl["predicate"], "formula predicate")

    def check_function(self, decl: AST) -> None:
        self.current_return_types = [p["annotation"] for p in decl["returns"]]
        scope = self.new_scope(self.global_scope)
        initialized: set[Symbol] = set()
        for param in decl["params"]:
            sym = self.declare(scope, param, "parameter")
            if sym:
                initialized.add(sym)
        for contract in decl["requires"]:
            value = self.expr(contract["expression"], scope, initialized)
            self.require(value, "bool", contract["expression"], "requires")
        for result in decl["returns"]:
            self.declare(scope, result, "return")
        for contract in decl["ensures"]:
            value = self.expr(contract["expression"], scope, initialized, postcondition=True)
            self.require(value, "bool", contract["expression"], "ensures")
        locals_: list[Symbol] = []
        first_block_local = len(self.block_locals)
        for local in decl["locals"]:
            sym = self.declare(scope, local, "local")
            if sym:
                locals_.append(sym)
        self.stmt(decl["body"], scope, initialized)
        for sym in locals_ + self.block_locals[first_block_local:]:
            if isinstance(sym.type, TypeVar):
                if sym.type.bound is None:
                    self.error(sym.declaration, f"cannot infer type of local '{sym.name}': no valid assignment")
                else:
                    sym.declaration["inferred_type"] = sym.type.bound

    def resolve(self, node: AST, scope: Scope, *, for_write: bool = False,
                initialized: set[Symbol] | None = None,
                postcondition: bool = False) -> Symbol | None:
        name = node["name"]
        sym = scope.lookup(name)
        if sym is None:
            if self.slides:
                self.error(node, f"use of undeclared '{name}'")
            else:
                self.error(node, f"undeclared name '{name}' (not declared in this scope)")
            node["inferred_type"] = None
            return None
        self.references.append((node, sym))
        node["inferred_type"] = sym.current_type()
        return sym

    def require(self, actual: str, expected: str, at: AST, context: str) -> bool:
        if actual == ERROR:
            return False
        if unify_types(actual, expected) is None:
            if self.slides and context in {"if condition", "while condition", "array index"}:
                self.error(at, f"{context} must be {expected}, got {actual}")
            else:
                self.error(at, f"{context}: expected {expected}, got {actual}")
            return False
        return True

    def argument_types(self, args: list[AST], sig: Signature, at: AST,
                       scope: Scope, initialized: set[Symbol],
                       postcondition: bool) -> bool:
        actual = [self.expr(arg, scope, initialized, postcondition=postcondition)
                  for arg in args]
        ok = True
        if len(actual) != len(sig.params):
            if self.slides:
                callee = at.get("callee", {}).get("name", "function")
                self.error(at, f"function '{callee}' expects {len(sig.params)} args, got {len(actual)}")
            else:
                self.error(at, f"wrong number of arguments: expected {len(sig.params)}, got {len(actual)}")
            ok = False
        for i, (arg_type, expected) in enumerate(zip(actual, sig.params), start=1):
            if arg_type != ERROR and unify_types(arg_type, expected) is None:
                if self.slides:
                    callee = at.get("callee", {}).get("name", "function")
                    self.error(args[i - 1], f"argument {i} of '{callee}': expected {expected}, got {arg_type}")
                else:
                    self.error(args[i - 1], f"argument {i}: expected {expected}, got {arg_type}")
                ok = False
            if arg_type == ERROR:
                ok = False
        return ok

    def call(self, node: AST, scope: Scope, initialized: set[Symbol],
             *, multi: bool, postcondition: bool = False) -> tuple[str, ...] | None:
        callee = node["callee"]
        sym = scope.lookup(callee["name"])
        if sym is None:
            self.error(callee, f"unknown function '{callee['name']}'")
            for arg in node["args"]:
                self.expr(arg, scope, initialized, postcondition=postcondition)
            callee["inferred_type"] = None
            node["inferred_type"] = None
            return None
        self.references.append((callee, sym))
        callee["inferred_type"] = sym.current_type()
        if sym.kind != "function" or sym.signature is None:
            self.error(callee, f"'{sym.name}' is not a function")
            for arg in node["args"]:
                self.expr(arg, scope, initialized, postcondition=postcondition)
            node["inferred_type"] = None
            return None
        valid = self.argument_types(node["args"], sym.signature, node, scope, initialized, postcondition)
        results = sym.signature.results
        if not multi and len(results) != 1:
            self.error(node, f"function '{sym.name}' returns {len(results)} values; expression requires exactly one")
            valid = False
        node["inferred_type"] = (
            (results[0] if len(results) == 1 else "tuple(" + ", ".join(results) + ")")
            if valid else None
        )
        return results if valid else None

    def formula_ref(self, node: AST, scope: Scope, initialized: set[Symbol],
                    postcondition: bool) -> str:
        name = node["name"]
        sym = scope.lookup(name)
        valid_target = (sym is not None and sym.signature is not None and
                        (sym.kind == "formula" or
                         (sym.kind == "function" and sym.signature.results == ("bool",))))
        if sym is None:
            self.error(node, f"undeclared formula '{name}'")
        elif not valid_target:
            self.error(node, f"'{name}' is not a formula")
        if valid_target and sym is not None and sym.signature is not None:
            valid = self.argument_types(node["args"], sym.signature, node,
                                        scope, initialized, postcondition)
            node["resolved_symbol"] = {
                "name": sym.name, "kind": sym.kind, "scope_id": sym.scope_id,
            }
        else:
            valid = False
            for arg in node["args"]:
                self.expr(arg, scope, initialized, postcondition=postcondition)
        node["inferred_type"] = "bool" if valid else None
        return "bool" if valid else ERROR

    def expr(self, node: AST, scope: Scope, initialized: set[Symbol],
             *, postcondition: bool = False) -> str:
        kind = node["type"]
        typ = ERROR
        if kind == "Int":
            typ = "int"
        elif kind == "Bool":
            typ = "bool"
        elif kind == "Identifier":
            sym = self.resolve(node, scope, initialized=initialized, postcondition=postcondition)
            if sym is not None:
                typ = sym.current_type() or ERROR
                if sym.kind == "local" and typ == ERROR:
                    self.error(node, f"cannot use local '{sym.name}' before its type is inferred")
        elif kind == "Call":
            results = self.call(node, scope, initialized, multi=False, postcondition=postcondition)
            typ = results[0] if results is not None else ERROR
        elif kind == "FormulaRef":
            typ = self.formula_ref(node, scope, initialized, postcondition)
        elif kind == "Unary":
            child = self.expr(node["expression"], scope, initialized, postcondition=postcondition)
            op = node["operator"]
            required = "int" if op == "-" else "bool"
            if self.require(child, required, node, f"unary '{op}'"):
                typ = required
        elif kind == "Binary":
            lhs = self.expr(node["left"], scope, initialized, postcondition=postcondition)
            rhs = self.expr(node["right"], scope, initialized, postcondition=postcondition)
            op = node["operator"]
            if lhs != ERROR and rhs != ERROR:
                if op in {"+", "-", "*", "/", "<", "<=", ">", ">="}:
                    if lhs != "int" or rhs != "int":
                        self.error(node, f"operator '{op}' requires int operands, got {lhs} and {rhs}")
                    else:
                        typ = "bool" if op in {"<", "<=", ">", ">="} else "int"
                elif op in {"==", "!="}:
                    if unify_types(lhs, rhs) is None:
                        self.error(node, f"operator '{op}' requires matching operand types, got {lhs} and {rhs}")
                    else:
                        typ = "bool"
                elif op in {"and", "or", "->"}:
                    if lhs != "bool" or rhs != "bool":
                        self.error(node, f"operator '{op}' requires bool operands, got {lhs} and {rhs}")
                    else:
                        typ = "bool"
                else:
                    self.error(node, f"unsupported operator '{op}'")
        elif kind == "Length":
            arg = self.expr(node["array"], scope, initialized, postcondition=postcondition)
            if arg != ERROR:
                if array_element_type(arg) is None:
                    self.error(node, f"length() argument: expected an array, got {arg}")
                else:
                    typ = "int"
        elif kind == "Index":
            arr = self.expr(node["array"], scope, initialized, postcondition=postcondition)
            idx = self.expr(node["index"], scope, initialized, postcondition=postcondition)
            elem = array_element_type(arr)
            if arr != ERROR and elem is None:
                msg = f"cannot index {arr}" if self.slides else f"array indexing: expected an array, got {arr}"
                self.error(node["array"], msg)
            ok_idx = self.require(idx, "int", node["index"], "array index")
            if elem is not None and ok_idx:
                typ = elem
        elif kind == "ArrayUpdate":
            array_node = node["array"]
            array_symbol = (scope.lookup(array_node["name"])
                            if array_node["type"] == "Identifier" else None)
            infer_array = (array_symbol is not None and array_symbol.kind == "local"
                           and isinstance(array_symbol.type, TypeVar)
                           and array_symbol.type.bound is None)
            if infer_array and array_symbol is not None:
                self.references.append((array_node, array_symbol))
                arr = None
            else:
                arr = self.expr(array_node, scope, initialized, postcondition=postcondition)
            idx = self.expr(node["index"], scope, initialized, postcondition=postcondition)
            val = self.expr(node["value"], scope, initialized, postcondition=postcondition)
            elem = array_element_type(arr) if arr is not None else (val if is_value_type(val) else None)
            if infer_array and not is_value_type(val) and val != ERROR:
                self.error(node["value"],
                           f"array update value: expected int or bool, got {val}")
            if arr not in {None, ERROR} and elem is None:
                self.error(node["array"], f"array update target: expected an array, got {arr}")
            ok_idx = self.require(idx, "int", node["index"], "array update index")
            ok_val = (self.require(val, elem, node["value"], "array update value")
                      if elem is not None else False)
            if elem is not None and ok_idx and ok_val:
                typ = elem + "[]"
        elif kind == "Quantifier":
            previous = scope.lookup(node["variable"]["name"])
            if previous is not None and previous.kind in {
                "parameter", "return", "local", "quantifier"
            }:
                p = previous.pos
                self.error(node["variable"],
                           f"redeclaration of quantifier variable '{previous.name}' "
                           f"(previous declaration at {p['line']}:{p['column']})")
            quant_scope = self.new_scope(scope)
            binder = self.declare(quant_scope, node["variable"], "quantifier")
            inner = set(initialized)
            if binder:
                inner.add(binder)
            predicate_type = self.expr(node["predicate"], quant_scope, inner, postcondition=postcondition)
            if self.require(predicate_type, "bool", node["predicate"], "quantifier predicate"):
                typ = "bool"
        else:
            self.error(node, f"unsupported expression node '{kind}'")
        node["inferred_type"] = None if typ == ERROR else typ
        return typ

    def write(self, target: AST, value_type: str, scope: Scope,
              initialized: set[Symbol]) -> None:
        if target["type"] != "Identifier":
            self.error(target, "assignment target must be a variable")
            return
        sym = self.resolve(target, scope, for_write=True)
        if sym is None:
            return
        if sym.kind not in {"return", "local"}:
            reason = "read-only parameter" if sym.kind == "parameter" else sym.kind
            self.error(target, f"cannot assign to '{sym.name}' ({reason})")
            return
        if value_type == ERROR:
            return
        if isinstance(sym.type, TypeVar):
            if not is_value_type(value_type):
                self.error(target, f"cannot infer local '{sym.name}' from non-value type {value_type}")
                return
            if sym.type.bound is None:
                sym.type.bound = value_type
            elif unify_types(sym.type.bound, value_type) is None:
                if self.slides:
                    self.error(target, f"cannot assign {value_type} to {sym.type.bound}")
                else:
                    self.error(target, f"assignment to '{sym.name}': expected {sym.type.bound}, got {value_type}")
                return
        elif unify_types(sym.type, value_type) is None:
            if self.slides:
                self.error(target, f"cannot assign {value_type} to {sym.type}")
            else:
                self.error(target, f"assignment to '{sym.name}': expected {sym.type}, got {value_type}")
            return
        initialized.add(sym)

    @staticmethod
    def annotate_original_target(target: AST) -> None:
        if target["type"] != "Index":
            return
        array, index = target["array"], target["index"]
        Analyzer.annotate_original_target(array)
        target["inferred_type"] = (
            array_element_type(array.get("inferred_type") or "")
            if index.get("inferred_type") == "int" else None
        )

    def stmt(self, node: AST, scope: Scope, initialized: set[Symbol]) -> set[Symbol]:
        kind = node["type"]
        state = set(initialized)
        if kind == "Block":
            child_scope = self.new_scope(scope)
            for statement in node["statements"]:
                state = self.stmt(statement, child_scope, state)
        elif kind == "VarDecl":
            sym = self.declare(scope, node, "local")
            if sym is not None:
                self.block_locals.append(sym)
            before = len(self.errors)
            actual = self.expr(node["value"], scope, state)
            if sym is not None and len(self.errors) == before:
                target = {"type": "Identifier", "name": node["name"], "pos": node["value"]["pos"]}
                self.write(target, actual, scope, state)
                node["inferred_type"] = sym.current_type()
        elif kind == "Return":
            values = [self.expr(value, scope, state) for value in node["values"]]
            if len(values) != len(self.current_return_types):
                self.error(node, f"return expects {len(self.current_return_types)} values, got {len(values)}")
            for i, (value, expected) in enumerate(zip(values, self.current_return_types)):
                self.require(value, expected, node["values"][i], f"return value {i + 1}")
        elif kind == "Assign":
            errors_before = len(self.errors)
            actual = self.expr(node["value"], scope, state)
            if len(self.errors) > errors_before:
                actual = ERROR
            self.write(node["target"], actual, scope, state)
            if node.get("original_target") is not None:
                self.original_targets.append(node["original_target"])
        elif kind == "MultiAssign":
            errors_before = len(self.errors)
            results = self.call(node["value"], scope, state, multi=True)
            if len(self.errors) > errors_before:
                results = None
            targets = node["targets"]
            if results is not None and len(targets) != len(results):
                self.error(node, f"wrong number of assignment targets: expected {len(results)}, got {len(targets)}")
            seen: set[str] = set()
            for i, target in enumerate(targets):
                if target["name"] in seen:
                    self.error(target, f"duplicate target '{target['name']}' in multiple assignment")
                seen.add(target["name"])
                self.write(target, results[i] if results is not None and i < len(results) and len(targets) == len(results) else ERROR, scope, state)
        elif kind == "If":
            cond = self.expr(node["condition"], scope, state)
            self.require(cond, "bool", node["condition"], "if condition")
            then_scope = self.new_scope(scope) if node["then"]["type"] == "VarDecl" else scope
            yes = self.stmt(node["then"], then_scope, set(state))
            else_scope = (self.new_scope(scope) if node["otherwise"] is not None
                          and node["otherwise"]["type"] == "VarDecl" else scope)
            no = (self.stmt(node["otherwise"], else_scope, set(state))
                  if node["otherwise"] is not None else set(state))
            state = yes & no
        elif kind == "While":
            cond = self.expr(node["condition"], scope, state)
            self.require(cond, "bool", node["condition"], "while condition")
            for invariant in node["invariants"]:
                inv = self.expr(invariant["expression"], scope, state)
                self.require(inv, "bool", invariant["expression"], "while invariant")
            body_scope = self.new_scope(scope) if node["body"]["type"] == "VarDecl" else scope
            self.stmt(node["body"], body_scope, set(state))
        elif kind in {"Assert", "Assume"}:
            predicate = self.expr(node["expression"], scope, state)
            self.require(predicate, "bool", node["expression"], kind.lower())
        else:
            self.error(node, f"unsupported statement '{kind}'")
        return state


def analyze_ast(ast: AST) -> list[SemanticDiagnostic]:
    checker = Analyzer(ast)
    checker.run()
    return checker.errors


def analyze_source(source: str, dfa: dict | None = None) -> SemanticResult:
    parsed = parse_source(source, dfa=dfa)
    diagnostics = [SemanticDiagnostic(item.message, item.pos, "syntax") for item in parsed.errors]
    if parsed.ast is not None:
        diagnostics.extend(analyze_ast(parsed.ast))
    return SemanticResult(parsed.ast, diagnostics)

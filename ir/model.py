from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

IR = dict[str, Any]


class IRCompileError(ValueError):
    pass


def var(name: str, typ: str = "int") -> IR:
    return {"kind": "var", "name": name, "type": typ}


def i32(value: int) -> int:
    return (int(value) + (1 << 31)) % (1 << 32) - (1 << 31)


def const(value: int | bool, typ: str | None = None) -> IR:
    typ = typ or ("bool" if isinstance(value, bool) else "int")
    return {"kind": "const", "value": i32(value) if typ == "int" else value, "type": typ}


def name_of(operand: IR) -> str | None:
    return operand["name"] if operand["kind"] == "var" else None


def copy_module(module: IR) -> IR:
    return copy.deepcopy(module)


class Lowerer:

    def __init__(self, ast: IR):
        self.ast = ast
        self.seq = 0
        self.labels = 0
        self.ins: list[IR] = []
        self.types: dict[str, str] = {}
        self.current: str = ""
        self.functions: dict[str, IR] = {}
        self.invariants: list[IR] = []
        self.names: dict[tuple[str, int], str] = {}

    def label(self) -> str:
        self.labels += 1
        return f"L{self.labels}"

    def temp(self, typ: str) -> IR:
        self.seq += 1
        key = f"$t{self.seq}"
        self.types[key] = typ
        return var(key, typ)

    def emit(self, op: str, **fields: Any) -> None:
        self.ins.append({"op": op, **fields})

    def ir_name(self, node: IR) -> str:
        symbol = node.get("resolved_symbol", node)
        key = (symbol["name"], symbol.get("scope_id", -1))
        return self.names.get(key, node["name"])

    @staticmethod
    def block_variables(node: IR) -> list[IR]:
        kind = node["type"]
        if kind == "VarDecl":
            return [node]
        if kind == "Block":
            return [var for stmt in node["statements"]
                    for var in Lowerer.block_variables(stmt)]
        if kind == "If":
            found = Lowerer.block_variables(node["then"])
            if node["otherwise"] is not None:
                found += Lowerer.block_variables(node["otherwise"])
            return found
        if kind == "While":
            return Lowerer.block_variables(node["body"])
        return []

    def type_of(self, node: IR) -> str:
        typ = node.get("inferred_type")
        if not typ or typ == "<error>":
            raise IRCompileError(f"missing HW3 type at {node.get('pos')}: {node.get('type')}")
        return typ

    def expr(self, node: IR) -> IR:
        kind = node["type"]
        typ = self.type_of(node)
        if kind in {"Int", "Bool"}:
            return const(node["value"], typ)
        if kind == "Identifier":
            return var(self.ir_name(node), typ)
        if kind == "Unary":
            a = self.expr(node["expression"])
            dest = self.temp(typ)
            self.emit("unop", dest=dest["name"], operator=node["operator"], args=[a])
            return dest
        if kind == "Binary":
            op = node["operator"]
            if op in {"and", "or", "->"}:
                return self.boolean_value(node)
            a = self.expr(node["left"])
            b = self.expr(node["right"])
            dest = self.temp(typ)
            self.emit("binop", dest=dest["name"], operator=op, args=[a, b])
            return dest
        if kind == "Length":
            a = self.expr(node["array"])
            dest = self.temp(typ)
            self.emit("length", dest=dest["name"], args=[a])
            return dest
        if kind == "Index":
            arr = self.expr(node["array"])
            idx = self.expr(node["index"])
            dest = self.temp(typ)
            self.emit("index", dest=dest["name"], args=[arr, idx])
            return dest
        if kind == "ArrayUpdate":
            arr = self.expr(node["array"])
            idx = self.expr(node["index"])
            value = self.expr(node["value"])
            dest = self.temp(typ)
            self.emit("array_set", dest=dest["name"], args=[arr, idx, value])
            return dest
        if kind == "Call":
            args = [self.expr(a) for a in node["args"]]
            dest = self.temp(typ)
            self.emit("call", callee=node["callee"]["name"], destinations=[dest["name"]], args=args)
            return dest
        if kind == "FormulaRef":
            args = [self.expr(a) for a in node["args"]]
            dest = self.temp("bool")
            if node.get("resolved_symbol", {}).get("kind") == "function":
                self.emit("call", callee=node["name"],
                          destinations=[dest["name"]], args=args)
            else:
                self.emit("formula_call", dest=dest["name"],
                          callee=node["name"], args=args)
            return dest
        if kind == "Quantifier":
            raise IRCompileError("unbounded forall/exists cannot be lowered to executable IR; contract verification is outside HW4")
        raise IRCompileError(f"unsupported expression in IR: {kind}")

    def boolean_value(self, node: IR) -> IR:
        dest = self.temp("bool")
        yes, no, end = self.label(), self.label(), self.label()
        self.branch_condition(node, yes, no)
        self.emit("label", label=yes)
        self.emit("copy", dest=dest["name"], args=[const(True)])
        self.emit("jump", label=end)
        self.emit("label", label=no)
        self.emit("copy", dest=dest["name"], args=[const(False)])
        self.emit("label", label=end)
        return dest

    def branch_condition(self, node: IR, yes: str, no: str) -> None:
        if node["type"] == "Unary" and node["operator"] == "not":
            self.branch_condition(node["expression"], no, yes)
            return
        if node["type"] == "Binary":
            op = node["operator"]
            if op in {"and", "or", "->"}:
                middle = self.label()
                if op == "and":
                    self.branch_condition(node["left"], middle, no)
                    self.emit("label", label=middle)
                    self.branch_condition(node["right"], yes, no)
                elif op == "or":
                    self.branch_condition(node["left"], yes, middle)
                    self.emit("label", label=middle)
                    self.branch_condition(node["right"], yes, no)
                else:
                    self.branch_condition(node["left"], middle, yes)
                    self.emit("label", label=middle)
                    self.branch_condition(node["right"], yes, no)
                return
        v = self.expr(node)
        self.emit("branch", args=[v], true=yes, false=no)

    def stmt(self, node: IR) -> None:
        kind = node["type"]
        if kind == "Block":
            for s in node["statements"]:
                self.stmt(s)
        elif kind == "VarDecl":
            value = self.expr(node["value"])
            self.emit("copy", dest=self.ir_name(node), args=[value])
        elif kind == "Assign":
            value = self.expr(node["value"])
            self.emit("copy", dest=self.ir_name(node["target"]), args=[value])
        elif kind == "Return":
            values = [self.expr(value) for value in node["values"]]
            self.emit("return", args=values)
        elif kind == "MultiAssign":
            call = node["value"]
            args = [self.expr(a) for a in call["args"]]
            targets = [self.ir_name(item) for item in node["targets"]]
            self.emit("call", callee=call["callee"]["name"], destinations=targets, args=args)
        elif kind == "If":
            yes, no = self.label(), self.label()
            self.branch_condition(node["condition"], yes, no)
            self.emit("label", label=yes)
            self.stmt(node["then"])
            if node["otherwise"] is None:
                self.emit("label", label=no)
            else:
                end = self.label()
                if self.ins[-1]["op"] != "return":
                    self.emit("jump", label=end)
                self.emit("label", label=no)
                self.stmt(node["otherwise"])
                if self.ins[-1]["op"] != "return":
                    self.emit("label", label=end)
                elif any(ins["op"] == "jump" and ins["label"] == end
                         for ins in self.ins):
                    self.emit("label", label=end)
        elif kind == "While":
            begin, body, end = self.label(), self.label(), self.label()
            self.invariants.append({"header": begin, "predicates": copy.deepcopy(node["invariants"]),
                                    "source_pos": copy.deepcopy(node.get("pos"))})
            self.emit("label", label=begin)
            self.branch_condition(node["condition"], body, end)
            self.emit("label", label=body)
            self.stmt(node["body"])
            self.emit("jump", label=begin)
            self.emit("label", label=end)
        elif kind in {"Assert", "Assume"}:
            arg = self.expr(node["expression"])
            self.emit(kind.lower(), args=[arg])
        else:
            raise IRCompileError(f"unsupported statement in IR: {kind}")

    def lower(self) -> IR:
        if self.ast.get("type") != "Program":
            raise IRCompileError("expected annotated Program AST from HW3")
        formulas: dict[str, IR] = {}
        for d in self.ast["declarations"]:
            if d["type"] == "Formula":
                formulas[d["name"]] = copy.deepcopy(d)
                continue
            if d["type"] != "Function":
                raise IRCompileError(f"unsupported declaration {d['type']}")
            self.ins, self.types, self.invariants, self.names = [], {}, [], {}
            params, returns, locals_ = [], [], []
            declarations = [
                (d["params"], params),
                (d["returns"], returns),
                (d["locals"] + self.block_variables(d["body"]), locals_),
            ]
            for nodes, output in declarations:
                for declaration in nodes:
                    typ = declaration.get("inferred_type") or declaration.get("annotation")
                    if not typ:
                        raise IRCompileError(f"missing type for {declaration['name']} in function {d['name']}")
                    source_name = declaration["name"]
                    if "scope_id" not in declaration:
                        raise IRCompileError(f"missing HW3 type/symbol for {declaration['name']}")
                    scope_id = declaration["scope_id"]
                    name = source_name
                    if name in self.types:
                        name = f"$v{scope_id}_{source_name}"
                    self.names[(source_name, scope_id)] = name
                    self.types[name] = typ
                    output.append({"name": name, "type": typ})
            self.stmt(d["body"])
            if not self.ins or self.ins[-1]["op"] != "return":
                self.emit("return", args=[var(r["name"], r["type"]) for r in returns])
            self.functions[d["name"]] = {
                "name": d["name"], "params": params, "returns": returns,
                "locals": locals_, "types": self.types.copy(),
                "instructions": self.ins,
                "contracts": {"requires": copy.deepcopy(d["requires"]),
                              "ensures": copy.deepcopy(d["ensures"])},
                "loop_invariants": self.invariants,
                "source_pos": copy.deepcopy(d.get("pos")),
            }
        return {"version": 1, "language": "Funny", "functions": self.functions,
                "formulas": formulas}


def lower_ast(ast: IR) -> IR:
    return Lowerer(ast).lower()


def definitions(ins: IR) -> set[str]:
    if ins["op"] == "call":
        return set(ins["destinations"])
    return {ins["dest"]} if "dest" in ins else set()


def uses(ins: IR) -> set[str]:
    operands = ins.get("args", [])
    return {n for a in operands if (n := name_of(a)) is not None}


def is_pure(ins: IR) -> bool:
    return ins["op"] in {"copy", "unop", "binop"} and ins.get("operator") != "/"


def fmt_operand(o: IR) -> str:
    if o["kind"] == "var":
        return o["name"]
    return str(o["value"]).lower() if isinstance(o["value"], bool) else str(o["value"])


def fmt_instruction(i: IR) -> str:
    op, args = i["op"], [fmt_operand(a) for a in i.get("args", [])]
    if op == "label":
        return f"{i['label']}:"
    if op == "jump":
        return f"goto {i['label']}"
    if op == "branch":
        return f"if {args[0]} goto {i['true']} else {i['false']}"
    if op == "return":
        return f"return {', '.join(args)}"
    if op == "call":
        return f"{', '.join(i['destinations'])} = call {i['callee']}({', '.join(args)})"
    if op == "formula_call":
        return f"{i['dest']} = formula {i['callee']}({', '.join(args)})"
    if op == "copy":
        return f"{i['dest']} = {args[0]}"
    if op == "binop":
        return f"{i['dest']} = {args[0]} {i['operator']} {args[1]}"
    if op == "unop":
        return f"{i['dest']} = {i['operator']} {args[0]}"
    if op in {"assert", "assume"}:
        return f"{op} {args[0]}"
    if op == "index":
        return f"{i['dest']} = {args[0]}[{args[1]}]"
    if op == "array_set":
        return f"{i['dest']} = set({', '.join(args)})"
    if op == "length":
        return f"{i['dest']} = length({args[0]})"
    raise ValueError(f"unknown IR instruction {op}")


def format_ir(module: IR) -> str:
    parts: list[str] = []
    for fname, fn in module["functions"].items():
        params = ", ".join(f"{p['name']}: {p['type']}" for p in fn["params"])
        parts.append(f"function {fname}({params}):")
        parts.extend("  " + fmt_instruction(i) for i in fn["instructions"])
    return "\n".join(parts) + "\n"

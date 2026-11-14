from __future__ import annotations

from .cfg import build_cfg, liveness
from .model import const, definitions, i32, is_pure, uses

OPTIMIZATIONS = frozenset({"const", "algebraic", "dce", "cse"})
I32_MIN = -(1 << 31)


def trunc_div(a: int, b: int) -> int:
    if b == 0:
        raise ZeroDivisionError("integer division by zero")
    if a == I32_MIN and b == -1:
        raise OverflowError("signed division overflow")
    return (abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1)


def evaluate_unop(op, a):
    if op == "-":
        return i32(-a)
    if op == "not":
        return not a
    raise ValueError(op)


def evaluate_binop(op, a, b):
    if op == "+":
        return i32(a + b)
    if op == "-":
        return i32(a - b)
    if op == "*":
        return i32(a * b)
    if op == "/":
        return trunc_div(a, b)
    if op == "==":
        return a == b
    if op == "!=":
        return a != b
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    if op == ">=":
        return a >= b
    if op == "and":
        return a and b
    if op == "or":
        return a or b
    if op == "->":
        return (not a) or b
    raise ValueError(op)


def propagate_constants(function: dict) -> None:
    code = function["instructions"]
    for block in build_cfg(function)["blocks"]:
        values: dict[str, dict] = {}
        for pos in range(block["start"], block["end"]):
            ins = code[pos]
            ins["args"] = [values[a["name"]].copy() if a["kind"] == "var" and a["name"] in values else a
                           for a in ins.get("args", [])]
            if ins["op"] in {"binop", "unop"} and all(a["kind"] == "const" for a in ins["args"]):
                original_op = ins["op"]
                try:
                    result = (evaluate_binop(ins["operator"], *(a["value"] for a in ins["args"]))
                              if original_op == "binop" else evaluate_unop(ins["operator"], ins["args"][0]["value"]))
                except (ZeroDivisionError, OverflowError):
                    result = None
                if result is not None:
                    dest = ins["dest"]
                    ins.clear()
                    ins.update({"op": "copy", "dest": dest,
                                "args": [const(result, function["types"][dest])]})
            for dest in definitions(ins):
                values.pop(dest, None)
            if ins["op"] == "copy" and ins["args"][0]["kind"] == "const":
                values[ins["dest"]] = ins["args"][0]


def algebraic_simplify(function: dict) -> None:
    for ins in function["instructions"]:
        if ins["op"] != "binop":
            continue
        a, b = ins["args"]
        op = ins["operator"]
        def lit(operand, val):
            return operand["kind"] == "const" and operand["value"] == val
        value = None
        if op == "+":
            if lit(b, 0):
                value = a
            elif lit(a, 0):
                value = b
        elif op == "-" and lit(b, 0):
            value = a
        elif op == "*":
            if lit(a, 0) or lit(b, 0):
                value = const(0)
            elif lit(b, 1):
                value = a
            elif lit(a, 1):
                value = b
        elif op == "/" and lit(b, 1):
            value = a
        if value is not None:
            dest = ins["dest"]
            ins.clear()
            ins.update({"op": "copy", "dest": dest, "args": [value]})


def common_subexpressions(function: dict) -> None:
    code = function["instructions"]
    for block in build_cfg(function)["blocks"]:
        seen: dict[tuple, str] = {}
        for pos in range(block["start"], block["end"]):
            ins = code[pos]
            op = ins["op"]
            key = None
            if op in {"binop", "unop"} and is_pure(ins):
                operands = tuple((a["kind"], a.get("name", a.get("value"))) for a in ins["args"])
                key = (op, ins["operator"], operands)
                prior = seen.get(key)
                if prior is not None and ins["dest"] != prior:
                    dest = ins["dest"]
                    ins.clear()
                    ins.update({"op": "copy", "dest": dest,
                                "args": [{"kind": "var", "name": prior, "type": function["types"][prior]}]})
            destinations = definitions(ins)
            seen = {k: v for k, v in seen.items()
                    if v not in destinations and not any(arg[0] == "var" and arg[1] in destinations
                                                           for arg in k[2])}
            if key is not None and ins["op"] in {"binop", "unop"}:
                seen[key] = ins["dest"]


def eliminate_dead_code(function: dict) -> None:
    while True:
        code = function["instructions"]
        lv = liveness(function)
        remove = []
        for pos, ins in enumerate(code):
            defs = definitions(ins)
            if (defs and is_pure(ins) and
                    defs.isdisjoint(lv["instructions"][pos]["after"])):
                remove.append(pos)
        if not remove:
            return
        to_remove = set(remove)
        function["instructions"] = [ins for pos, ins in enumerate(code) if pos not in to_remove]


def optimize(module: dict, enabled: set[str] | frozenset[str]) -> dict:
    import copy
    unknown = enabled - OPTIMIZATIONS
    if unknown:
        raise ValueError(f"unknown optimizations: {', '.join(sorted(unknown))}")
    result = copy.deepcopy(module)
    for fn in result["functions"].values():
        if "const" in enabled:
            propagate_constants(fn)
        if "algebraic" in enabled:
            algebraic_simplify(fn)
        if "const" in enabled:
            propagate_constants(fn)
        if "cse" in enabled:
            common_subexpressions(fn)
        if "dce" in enabled:
            eliminate_dead_code(fn)
        present = set().union(*(definitions(i) | uses(i) for i in fn["instructions"]))
        fn["types"] = {k: v for k, v in fn["types"].items()
                       if not k.startswith("$t") or k in present}
    return result

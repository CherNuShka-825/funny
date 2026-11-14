from __future__ import annotations

import copy
from .model import i32
from .optimize import evaluate_binop, evaluate_unop


class UndefinedValue(RuntimeError):
    pass


_UNDEF = object()


def norm(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return i32(value)
    if isinstance(value, list):
        return [norm(x) for x in value]
    return copy.deepcopy(value)


class Runner:
    def __init__(self, module: dict, *, assert_enabled: bool = True,
                 assume_enabled: bool = False, max_steps: int = 100000):
        self.module = module
        self.assert_enabled = assert_enabled
        self.assume_enabled = assume_enabled
        self.max_steps = max_steps
        self.steps = 0

    def operand(self, item, env):
        if item["kind"] == "const":
            return norm(item["value"])
        name = item["name"]
        value = env.get(name, _UNDEF)
        if value is _UNDEF:
            raise UndefinedValue(f"read of undefined Funny value {name!r}")
        return norm(value)

    def predicate(self, node, env):
        kind = node["type"]
        if kind in {"Int", "Bool"}:
            return norm(node["value"])
        if kind == "Identifier":
            value = env.get(node["name"], _UNDEF)
            if value is _UNDEF:
                raise UndefinedValue(node["name"])
            return value
        if kind == "Unary":
            return evaluate_unop(node["operator"], self.predicate(node["expression"], env))
        if kind == "Binary":
            a = self.predicate(node["left"], env)
            op = node["operator"]
            if op == "and":
                return bool(a) and bool(self.predicate(node["right"], env))
            if op == "or":
                return bool(a) or bool(self.predicate(node["right"], env))
            if op == "->":
                return (not a) or bool(self.predicate(node["right"], env))
            return evaluate_binop(op, a, self.predicate(node["right"], env))
        if kind == "Length":
            return len(self.predicate(node["array"], env))
        if kind in {"Index", "ArrayUpdate"}:
            array = self.predicate(node["array"], env)
            index = self.predicate(node["index"], env)
            if kind == "ArrayUpdate":
                value = self.predicate(node["value"], env)
            if not 0 <= index < len(array):
                raise IndexError("Funny array index out of bounds")
            if kind == "Index":
                return norm(array[index])
            result = copy.deepcopy(array)
            result[index] = norm(value)
            return result
        if kind == "FormulaRef":
            vals = [self.predicate(a, env) for a in node["args"]]
            if node.get("resolved_symbol", {}).get("kind") == "function":
                result = self.run(node["name"], *vals)
                if len(result) != 1:
                    raise ValueError("predicate function has multiple results")
                return result[0]
            return self.formula(node["name"], vals)
        if kind == "Call":
            vals = [self.predicate(a, env) for a in node["args"]]
            result = self.run(node["callee"]["name"], *vals)
            if len(result) != 1:
                raise ValueError("expression function has multiple results")
            return result[0]
        if kind == "Quantifier":
            raise NotImplementedError("unbounded quantifier runtime evaluation is not provided")
        raise ValueError(f"unsupported predicate {kind}")

    def formula(self, name, vals):
        form = self.module["formulas"].get(name)
        if form is None:
            raise ValueError(f"unknown formula {name}")
        if len(vals) != len(form["params"]):
            raise ValueError("formula argument count")
        return bool(self.predicate(form["predicate"], dict(zip((a["name"] for a in form["params"]), vals))))

    def run(self, name: str, *params):
        fn = self.module["functions"].get(name)
        if fn is None:
            raise ValueError(f"unknown function {name}")
        if len(params) != len(fn["params"]):
            raise ValueError("wrong argument count")
        env = {n: _UNDEF for n in fn["types"]}
        for formal, value in zip(fn["params"], params):
            env[formal["name"]] = norm(value)
        code = fn["instructions"]
        labels = {ins["label"]: pos for pos, ins in enumerate(code) if ins["op"] == "label"}
        pc = 0
        while pc < len(code):
            self.steps += 1
            if self.steps > self.max_steps:
                raise RuntimeError("IR execution exceeded step budget")
            ins = code[pc]
            op = ins["op"]
            values = [self.operand(a, env) for a in ins.get("args", [])]
            if op == "label":
                pass
            elif op == "copy":
                env[ins["dest"]] = norm(values[0])
            elif op == "binop":
                env[ins["dest"]] = norm(evaluate_binop(ins["operator"], *values))
            elif op == "unop":
                env[ins["dest"]] = norm(evaluate_unop(ins["operator"], values[0]))
            elif op == "length":
                env[ins["dest"]] = len(values[0])
            elif op == "index":
                arr, idx = values
                if idx < 0 or idx >= len(arr):
                    raise IndexError("Funny array index out of bounds")
                env[ins["dest"]] = norm(arr[idx])
            elif op == "array_set":
                arr, idx, new_value = values
                if idx < 0 or idx >= len(arr):
                    raise IndexError("Funny array index out of bounds")
                result = copy.deepcopy(arr)
                result[idx] = norm(new_value)
                env[ins["dest"]] = result
            elif op == "formula_call":
                env[ins["dest"]] = self.formula(ins["callee"], values)
            elif op == "call":
                output = self.run(ins["callee"], *values)
                if len(output) != len(ins["destinations"]):
                    raise ValueError("return arity mismatch")
                for dst, val in zip(ins["destinations"], output):
                    env[dst] = norm(val)
            elif op == "jump":
                pc = labels[ins["label"]]
                continue
            elif op == "branch":
                pc = labels[ins["true"] if values[0] else ins["false"]]
                continue
            elif op == "return":
                return tuple(norm(x) for x in values)
            elif op == "assert":
                if self.assert_enabled and not values[0]:
                    raise AssertionError(f"Funny assert failed in {name}")
            elif op == "assume":
                if self.assume_enabled and not values[0]:
                    raise AssertionError(f"Funny assume failed in {name}")
            else:
                raise ValueError(f"unknown IR op: {op}")
            pc += 1
        raise RuntimeError(f"function {name} reached end without return")


def execute(module, function, *args, **opts):
    return Runner(module, **opts).run(function, *args)

from __future__ import annotations

from dataclasses import dataclass
from semantic.analyzer import analyze_source
from ir.model import IRCompileError


def smt(op, *args):
    return f"({op} {' '.join(args)})"


def conj(*args):
    args = [a for a in args if a != "true"]
    if not args:
        return "true"
    if len(args) == 1:
        return args[0]
    return smt("and", *args)


def implies(a, b):
    if a == "true":
        return b
    if b == "true":
        return "true"
    return smt("=>", a, b)


def neg(a):
    return smt("not", a)


def key(node):
    symbol = node.get("resolved_symbol", node)
    return symbol["name"], symbol["scope_id"]


def sort(typ):
    if typ == "int":
        return "Int"
    if typ == "bool":
        return "Bool"
    if typ in {"int[]", "bool[]"}:
        return f"(Array Int {sort(typ[:-2])})"
    raise IRCompileError(f"VC: unsupported type {typ}")


@dataclass(frozen=True)
class Term:
    code: str
    typ: str
    length: str | None = None
    safe: str = "true"

    def value(self):
        return Term(self.code, self.typ, self.length)


class WP:
    def __init__(self, formulas):
        self.formulas = formulas
        self.declarations = []
        self.counter = 0
        self.active = set()

    def fresh(self, hint, typ):
        self.counter += 1
        name = f"v{self.counter}_{hint}"
        self.declarations.append((name, sort(typ)))
        length = None
        if typ.endswith("[]"):
            length = name + "_length"
            self.declarations.append((length, "Int"))
        return Term(name, typ, length)

    def bounds(self, arr, idx):
        return conj(smt("<=", "0", idx.code), smt("<", idx.code, arr.length))

    def valid_lengths(self, env):
        return conj(*(smt(">=", v.length, "0") for v in env.values() if v.length is not None))

    def expression(self, node, env):
        kind = node["type"]
        typ = node["inferred_type"]
        expr = lambda n: self.expression(n, env)
        if kind == "Int":
            return Term(str(node["value"]), "int")
        if kind == "Bool":
            return Term(str(node["value"]).lower(), "bool")
        if kind == "Identifier":
            return env[key(node)]
        if kind == "Unary":
            a = expr(node["expression"])
            return Term(smt("not" if node["operator"] == "not" else "-", a.code), typ, safe=a.safe)
        if kind == "Binary":
            a, b = expr(node["left"]), expr(node["right"])
            op = node["operator"]
            safe = conj(a.safe, b.safe)
            if op in {"and", "or", "->"}:
                guard = neg(a.code) if op == "or" else a.code
                safe = conj(a.safe, implies(guard, b.safe))
            if op == "/":
                absa = smt("ite", smt("<", a.code, "0"), smt("-", a.code), a.code)
                absb = smt("ite", smt("<", b.code, "0"), smt("-", b.code), b.code)
                quotient = smt("div", absa, absb)
                same = smt("=", smt("<", a.code, "0"), smt("<", b.code, "0"))
                code = smt("ite", same, quotient, smt("-", quotient))
                safe = conj(safe, neg(smt("=", b.code, "0")))
            elif op in {"==", "!="} and a.length is not None:
                self.counter += 1
                i = f"q{self.counter}"
                equal = conj(smt("=", a.length, b.length), f"(forall (({i} Int)) {implies(conj(smt('<=', '0', i), smt('<', i, a.length)), smt('=', smt('select', a.code, i), smt('select', b.code, i)))})")
                code = neg(equal) if op == "!=" else equal
            elif op == "!=":
                code = neg(smt("=", a.code, b.code))
            else:
                code = smt({"==": "=", "->": "=>"}.get(op, op), a.code, b.code)
            return Term(code, typ, safe=safe)
        if kind == "Length":
            a = expr(node["array"])
            return Term(a.length, "int", safe=a.safe)
        if kind in {"Index", "ArrayUpdate"}:
            a, i = expr(node["array"]), expr(node["index"])
            safe = conj(a.safe, i.safe, self.bounds(a, i))
            if kind == "Index":
                return Term(smt("select", a.code, i.code), typ, safe=safe)
            v = expr(node["value"])
            return Term(smt("store", a.code, i.code, v.code), typ, a.length, conj(safe, v.safe))
        if kind == "Quantifier":
            var = node["variable"]
            typ = var["inferred_type"]
            if typ not in {"int", "bool"}:
                raise IRCompileError("VC: only scalar quantifiers")
            self.counter += 1
            name = f"q{self.counter}"
            pred = self.expression(node["predicate"], {**env, key(var): Term(name, typ)})
            quantifier = node["quantifier"]
            return Term(f"({quantifier} (({name} {sort(typ)})) {pred.code})", "bool")
        if kind == "FormulaRef" and node["name"] in self.formulas:
            name = node["name"]
            if name in self.active:
                raise IRCompileError("VC: recursive formula is unsupported")
            form = self.formulas[name]
            args = [expr(a) for a in node["args"]]
            self.active.add(name)
            try:
                pred = self.expression(form["predicate"], {key(p): a.value() for p, a in zip(form["params"], args)})
            finally:
                self.active.remove(name)
            return Term(pred.code, "bool", safe=conj(*(a.safe for a in args), pred.safe))
        raise IRCompileError(f"VC: unsupported expression {kind} (function calls require modular contracts)")

    def predicate(self, clauses, env):
        return conj(*(self.expression(c.get("expression", c), env).code for c in clauses))

    def modified(self, stmt):
        kind = stmt["type"]
        if kind == "Assign":
            return {key(stmt["target"])}
        if kind == "VarDecl":
            return {key(stmt)}
        if kind == "Block":
            return set().union(*(self.modified(s) for s in stmt["statements"]))
        if kind == "If":
            return self.modified(stmt["then"]) | (self.modified(stmt["otherwise"]) if stmt["otherwise"] else set())
        if kind == "While":
            return self.modified(stmt["body"])
        return set()

    def wp(self, stmt, cont, env):
        kind = stmt["type"]
        if kind == "Block":
            for s in reversed(stmt["statements"]):
                prior = cont
                cont = lambda state, s=s, prior=prior: self.wp(s, prior, state)
            return cont(env)
        if kind in {"Assign", "VarDecl"}:
            dest = key(stmt["target"] if kind == "Assign" else stmt)
            v = self.expression(stmt["value"], env)
            return conj(v.safe, cont({**env, dest: v.value()}))
        if kind == "If":
            c = self.expression(stmt["condition"], env)
            a = self.wp(stmt["then"], cont, env)
            b = self.wp(stmt["otherwise"], cont, env) if stmt["otherwise"] is not None else cont(env)
            return conj(c.safe, implies(c.code, a), implies(neg(c.code), b))
        if kind == "While":
            if not stmt["invariants"]:
                raise IRCompileError("VC: loop invariant required")
            inv = lambda state: self.predicate(stmt["invariants"], state)
            loop_env = dict(env)
            for k in sorted(self.modified(stmt["body"])):
                loop_env[k] = self.fresh(k[0] + "_loop", env[k].typ)
            c = self.expression(stmt["condition"], loop_env)
            head = conj(self.valid_lengths(loop_env), inv(loop_env))
            preservation = self.wp(stmt["body"], inv, loop_env)
            exit_ = cont(loop_env)
            return conj(inv(env), implies(head, conj(c.safe, implies(c.code, preservation), implies(neg(c.code), exit_))))
        if kind in {"Assert", "Assume"}:
            p = self.expression(stmt["expression"], env)
            return conj(p.safe, conj(p.code, cont(env)) if kind == "Assert" else implies(p.code, cont(env)))
        if kind == "Return":
            vals = [self.expression(v, env) for v in stmt["values"]]
            return conj(*(v.safe for v in vals), self.post({**env, **{k: v.value() for k, v in zip(self.returns, vals)}}))
        raise IRCompileError(f"VC: unsupported statement {kind}")

    def function(self, fn):
        env = {}
        def declare(n):
            k = key(n)
            if k not in env:
                env[k] = self.fresh(k[0], n["inferred_type"])
        def walk(n):
            if isinstance(n, dict):
                if n.get("type") == "VarDecl":
                    declare(n)
                for v in n.values():
                    walk(v)
            elif isinstance(n, list):
                for v in n:
                    walk(v)
        for p in fn["params"] + fn["returns"] + fn["locals"]:
            declare(p)
        walk(fn["body"])
        self.returns = [key(n) for n in fn["returns"]]
        self.post = lambda state: self.predicate(fn["ensures"], state)
        pre = conj(self.valid_lengths(env), self.predicate(fn["requires"], env))
        vc = implies(pre, self.wp(fn["body"], self.post, env))
        declarations = "\n".join(f"(declare-const {n} {t})" for n, t in self.declarations)
        return declarations + "\n" + f"(assert (not {vc}))\n"


def verification_conditions(source, function=None):
    result = analyze_source(source)
    if result.errors:
        raise IRCompileError("\n".join(f"{e.phase} {e.pos['line']}:{e.pos['column']}: {e.message}" for e in result.errors))
    declarations = result.ast["declarations"]
    formulas = {d["name"]: d for d in declarations if d["type"] == "Formula"}
    functions = {d["name"]: d for d in declarations if d["type"] == "Function"}
    if function is not None:
        if function not in functions:
            raise IRCompileError(f"unknown function {function}")
        functions = {function: functions[function]}
    return {name: WP(formulas).function(fn) for name, fn in functions.items()}

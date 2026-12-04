from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ir import OPTIMIZATIONS, build_cfg, compile_ast, optimize
from ir.model import IRCompileError, i32
from semantic.analyzer import analyze_source

RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
RESERVED_CLASS_NAMES = frozenset("""
    abstract assert boolean break byte case catch char class const continue
    default do double else enum extends final finally float for goto if implements
    import instanceof int interface long native new package private protected
    public return short static strictfp super switch synchronized this throw throws
    transient try void volatile while true false null _ var yield record sealed permits
    ImmutableIntArray ImmutableArray RuntimeSupport String Integer Boolean Object
    System IllegalStateException IllegalArgumentException
""".split())


def java_type(typ, boxed=False):
    if typ == "int":
        return "Integer" if boxed else "int"
    if typ == "bool":
        return "Boolean" if boxed else "boolean"
    if typ == "int[]":
        return "ImmutableIntArray"
    if typ.endswith("[]"):
        return "ImmutableArray"
    raise IRCompileError(f"unsupported JVM type {typ}")


def return_type(fn):
    types = [r["type"] for r in fn["returns"]]
    if not types:
        return "void"
    if len(types) == 1:
        return java_type(types[0])
    return "int[]" if all(t == "int" for t in types) else "Object[]"


def function_method(name):
    return "fun_" + name


def formula_method(name):
    return "formula_" + name


def literal(value):
    return str(value).lower() if isinstance(value, bool) else str(i32(value))


def cast(expr, typ):
    boxed = java_type(typ, True)
    converted = f"(({boxed}) ({expr}))"
    if typ == "int":
        return converted + ".intValue()"
    if typ == "bool":
        return converted + ".booleanValue()"
    return converted


def binary(op, a, b, typ):
    if op == "/":
        return f"RuntimeSupport.div({a}, {b})"
    if op in {"==", "!="} and typ.endswith("[]"):
        return ("!" if op == "!=" else "") + f"{a}.equals({b})"
    if op == "->":
        return f"(!({a}) || ({b}))"
    op = {"and": "&&", "or": "||"}.get(op, op)
    return f"(({a}) {op} ({b}))"


def unary(op, value):
    return f"({'!' if op == 'not' else '-'}({value}))"


class JvmGenerator:
    def __init__(self, module, class_name):
        self.module = module
        self.class_name = class_name

    def predicate(self, node, names):
        kind = node["type"]
        def get(n):
            return self.predicate(n, names)
        if kind in {"Int", "Bool"}:
            return literal(node["value"])
        if kind == "Identifier":
            return names[node["name"]]
        if kind == "Unary":
            return unary(node["operator"], get(node["expression"]))
        if kind == "Binary":
            return binary(node["operator"], get(node["left"]), get(node["right"]), node["left"]["inferred_type"])
        if kind == "Length":
            return f"{get(node['array'])}.length()"
        if kind == "Index":
            arr = get(node["array"])
            value = f"{arr}.get({get(node['index'])})"
            return value if node["array"]["inferred_type"] == "int[]" else cast(value, node["inferred_type"])
        if kind == "ArrayUpdate":
            return f"{get(node['array'])}.with({get(node['index'])}, {get(node['value'])})"
        if kind in {"Call", "FormulaRef"}:
            name = node["callee"]["name"] if kind == "Call" else node["name"]
            target = function_method(name) if name in self.module["functions"] else formula_method(name)
            return f"{target}({', '.join(get(a) for a in node['args'])})"
        raise IRCompileError(f"formula runtime does not support {kind}")

    def formula(self, name, form):
        names = {p["name"]: f"p{i}" for i, p in enumerate(form["params"])}
        args = ", ".join(f"{java_type(p.get('inferred_type') or p['annotation'])} {names[p['name']]}" for p in form["params"])
        return f"static boolean {formula_method(name)}({args}) {{ return {self.predicate(form['predicate'], names)}; }}"

    def function(self, name, fn):
        names = {n: f"v{i}" for i, n in enumerate(fn["types"])}
        params = ", ".join(f"{java_type(p['type'])} p{i}" for i, p in enumerate(fn["params"]))
        initial = {p["name"]: f"p{i}" for i, p in enumerate(fn["params"])}
        lines = [f"public static {return_type(fn)} {function_method(name)}({params}) {{"]
        for n, t in fn["types"].items():
            lines.append(f"    {java_type(t, True)} {names[n]} = {initial.get(n, 'null')};")
        cfg = build_cfg(fn)["blocks"]
        labels = {ins["label"]: int(b["id"][1:]) for b in cfg for ins in b["instructions"] if ins["op"] == "label"}
        lines.extend(["    int pc = 1;", "    while (true) {", "        switch (pc) {"])

        def operand(a):
            if a["kind"] == "const":
                return literal(a["value"])
            return cast(f"RuntimeSupport.read({names[a['name']]})", a["type"])

        for block in cfg:
            lines.append(f"        case {block['id'][1:]}: {{")
            for i, ins in enumerate(block["instructions"]):
                op = ins["op"]
                a = [operand(x) for x in ins.get("args", [])]
                dst = names.get(ins.get("dest"))
                code = []
                if op == "label":
                    continue
                if op == "copy":
                    code = [f"{dst} = {a[0]};"]
                elif op == "binop":
                    code = [f"{dst} = {binary(ins['operator'], *a, ins['args'][0]['type'])};"]
                elif op == "unop":
                    code = [f"{dst} = {unary(ins['operator'], a[0])};"]
                elif op == "length":
                    code = [f"{dst} = {a[0]}.length();"]
                elif op == "index":
                    value = f"{a[0]}.get({a[1]})"
                    if ins["args"][0]["type"] != "int[]":
                        value = cast(value, fn["types"][ins["dest"]])
                    code = [f"{dst} = {value};"]
                elif op == "array_set":
                    code = [f"{dst} = {a[0]}.with({a[1]}, {a[2]});"]
                elif op == "formula_call":
                    code = [f"{dst} = {formula_method(ins['callee'])}({', '.join(a)});"]
                elif op == "call":
                    dests = ins["destinations"]
                    call = f"{function_method(ins['callee'])}({', '.join(a)})"
                    if len(dests) == 0:
                        code = [call + ";"]
                    elif len(dests) == 1:
                        code = [f"{names[dests[0]]} = {call};"]
                    else:
                        temp = f"tuple_{i}"
                        rt = return_type(self.module["functions"][ins["callee"]])
                        code = [f"{rt} {temp} = {call};"]
                        code += [f"{names[d]} = {cast(f'{temp}[{j}]', fn['types'][d]) if rt == 'Object[]' else f'{temp}[{j}]'};" for j, d in enumerate(dests)]
                elif op == "jump":
                    code = [f"pc = {labels[ins['label']]};", "break;"]
                elif op == "branch":
                    code = [f"pc = {a[0]} ? {labels[ins['true']]} : {labels[ins['false']]};", "break;"]
                elif op == "return":
                    if len(a) < 2:
                        code = ["return" + (" " + a[0] if a else "") + ";"]
                    else:
                        code = [f"return new {return_type(fn)} {{ {', '.join(a)} }};"]
                elif op in {"assert", "assume"}:
                    code = [f'RuntimeSupport.check({a[0]}, "{op}");']
                else:
                    raise IRCompileError(f"unsupported JVM operation {op}")
                lines.extend("            " + line for line in code)
            if block["instructions"][-1]["op"] not in {"jump", "branch", "return"}:
                if block["successors"]:
                    lines.extend([f"            pc = {block['successors'][0][1:]};", "            break;"])
                else:
                    lines.append('            throw new IllegalStateException("missing return");')
            lines.append("        }")
        lines.extend(['        default: throw new IllegalStateException("invalid block");', "        }", "    }", "}"])
        return "\n".join(lines)

    def launcher(self):
        fns = self.module["functions"]
        default = "main" if "main" in fns else next(iter(fns)) if len(fns) == 1 else ""
        lines = ["public static void main(String[] args) {", f"    String name = {json.dumps(default)};", "    int offset = 0;", '    if (args.length >= 2 && args[0].equals("--function")) { name = args[1]; offset = 2; }', "    switch (name) {"]
        for name, fn in fns.items():
            lines.extend([f"    case {json.dumps(name)}: {{", f'        if (args.length - offset != {len(fn["params"])}) throw new IllegalArgumentException("wrong argument count");'])
            args = [cast(f'RuntimeSupport.parse(args[offset + {i}], "{p["type"]}")', p["type"]) for i, p in enumerate(fn["params"])]
            call = f"{function_method(name)}({', '.join(args)})"
            if return_type(fn) == "void":
                lines.extend([f"        {call};", '        System.out.println("null");'])
            else:
                lines.append(f"        System.out.println(RuntimeSupport.json({call}));")
            lines.extend(["        return;", "    }"])
        lines.extend(['    default: throw new IllegalArgumentException("select a function with --function NAME");', "    }", "}"])
        return "\n".join(lines)

    def generate(self):
        used = {ins["callee"] for fn in self.module["functions"].values() for ins in fn["instructions"] if ins["op"] == "formula_call"}
        pending = list(used)
        while pending:
            form = self.module["formulas"][pending.pop()]
            def visit(node):
                if isinstance(node, dict):
                    if node.get("type") == "FormulaRef" and node["name"] in self.module["formulas"] and node["name"] not in used:
                        used.add(node["name"])
                        pending.append(node["name"])
                    for child in node.values():
                        visit(child)
                elif isinstance(node, list):
                    for child in node:
                        visit(child)
            visit(form["predicate"])
        parts = [self.formula(n, f) for n, f in self.module["formulas"].items() if n in used]
        parts.extend(self.function(n, f) for n, f in self.module["functions"].items())
        parts.append(self.launcher())
        body = "\n\n".join("\n".join("    " + line for line in part.splitlines()) for part in parts)
        return f"public final class {self.class_name} {{\n{body}\n}}\n"


def generate_java(module, class_name="FunnyProgram"):
    if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", class_name) or class_name in RESERVED_CLASS_NAMES:
        raise ValueError("invalid or reserved Java class name")
    return JvmGenerator(module, class_name).generate()


def checked_ir(source, *, flags=OPTIMIZATIONS, assertions=True, assumptions=False):
    checked = analyze_source(source)
    if checked.errors:
        raise IRCompileError("\n".join(f"{e.phase} {e.pos['line']}:{e.pos['column']}: {e.message}" for e in checked.errors))
    def prune(node):
        if isinstance(node, dict):
            if node.get("type") in ({"Assert"} if not assertions else set()) | ({"Assume"} if not assumptions else set()):
                node.clear()
                node.update(type="Block", statements=[])
            for v in node.values():
                prune(v)
        elif isinstance(node, list):
            for v in node:
                prune(v)
    prune(checked.ast)
    return optimize(compile_ast(checked.ast), set(flags))


def _command(args):
    result = subprocess.run([str(x) for x in args], text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"{args[0]} failed")
    return result


def compile_jvm(source, output, class_name="FunnyProgram", *, flags=OPTIMIZATIONS, assertions=True, assumptions=False, emit_java=False):
    module = checked_ir(source, flags=flags, assertions=assertions, assumptions=assumptions)
    java = generate_java(module, class_name)
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        classes = root / "runtime_classes"
        classes.mkdir()
        version = _command(["javac", "-version"])
        ver = (version.stdout + version.stderr).split()[-1]
        target = ["-source", "8", "-target", "8"] if ver.startswith("1.8") else ["--release", "8"]
        _command(["javac", *target, "-d", classes, *sorted(RUNTIME.glob("*.java"))])
        jar = root / "funny-runtime.jar"
        _command(["jar", "cf", jar, "-C", classes, "."])
        src = root / f"{class_name}.java"
        src.write_text(java, encoding="utf-8")
        _command(["javac", *target, "-cp", jar, "-d", root, src])
        shutil.copy2(jar, output / jar.name)
        shutil.copy2(root / f"{class_name}.class", output / f"{class_name}.class")
        if emit_java:
            shutil.copy2(src, output / src.name)
        else:
            (output / src.name).unlink(missing_ok=True)
    return output / f"{class_name}.class"


def run_jvm(output, class_name="FunnyProgram", args=(), function=None):
    output = Path(output).resolve()
    command = ["java", "-cp", os.pathsep.join([str(output), str(output / "funny-runtime.jar")]), class_name]
    if function:
        command += ["--function", function]
    command += [a if isinstance(a, str) else json.dumps(a) for a in args]
    return subprocess.run(command, text=True, capture_output=True)

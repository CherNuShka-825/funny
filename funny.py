import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from codegen import compile_jvm, run_jvm
from codegen.jvm import checked_ir
from ir import OPTIMIZATIONS, build_cfg, cfg_dot, compile_ast, execute, format_ir, optimize
from lexer.lexer import lex_with_positions
from parser.parser import load_dfa, parse_source
from semantic.analyzer import analyze_source
from verification import solve, verification_conditions


def _report_diagnostics(result):
    if result.errors:
        for error in result.errors:
            print(f"{error.pos['line']}:{error.pos['column']}: {error.message}", file=sys.stderr)
        return False
    return True


def _dump_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _interp_argument(text, type_name):
    value = json.loads(text)

    def valid(item, expected):
        if expected.endswith("[]"):
            return isinstance(item, list) and all(valid(v, expected[:-2]) for v in item)
        if expected == "bool":
            return type(item) is bool
        return expected == "int" and type(item) is int and -(2**31) <= item < 2**31

    if not valid(value, type_name):
        raise ValueError(f"expected {type_name} argument: {text}")
    return value


def main(argv=None):
    argument_parser = argparse.ArgumentParser(description="Funny compiler for JVM")
    subparsers = argument_parser.add_subparsers(dest="command", required=True)
    for name in ("tokens", "ast", "semantic", "tac", "cfg", "opt", "compile", "run", "interp", "vc", "verify"):
        command_parser = subparsers.add_parser(name)
        command_parser.add_argument("source", type=Path)
        if name in {"cfg", "opt", "compile", "run", "interp"}:
            command_parser.add_argument("--opt", default="const,algebraic,dce,cse" if name in {"opt", "compile", "run"} else "", help="comma-separated optimization passes; empty disables")
        if name == "cfg":
            command_parser.add_argument("--dot", action="store_true", help="emit Graphviz DOT")
        if name in {"compile", "run"}:
            command_parser.add_argument("-o", "--output", type=Path, default=Path("build"))
            command_parser.add_argument("--class-name", default="FunnyProgram")
            command_parser.add_argument("--no-assert", action="store_true")
            command_parser.add_argument("--assume", action="store_true")
            command_parser.add_argument("--emit-java", action="store_true")
        if name in {"run", "interp", "vc", "verify"}:
            command_parser.add_argument("--function")
        if name in {"run", "interp"}:
            command_parser.add_argument("--args", nargs="*", default=[], help="JSON values (quote arrays in the shell)")
        if name == "interp":
            command_parser.add_argument("--no-assert", action="store_true")
            command_parser.add_argument("--assume", action="store_true")
        if name == "verify":
            command_parser.add_argument("--timeout", type=int, default=10000, help="Z3 timeout in milliseconds")
    args = argument_parser.parse_args(argv)
    try:
        source = args.source.read_text(encoding="utf-8")
        command = args.command
        if command == "tokens":
            _dump_json([asdict(t) for t in lex_with_positions(source, load_dfa()) if t.kind != "EOF"])
            return 0
        if command == "ast":
            result = parse_source(source)
            _dump_json(result.to_dict())
            return 0 if _report_diagnostics(result) else 1
        if command in {"vc", "verify"}:
            vcs = verification_conditions(source, args.function)
            if not vcs:
                raise ValueError("no functions to verify")
            failed = False
            for name, vc in vcs.items():
                if command == "vc":
                    print(f"; {name}\n{vc}(check-sat)\n(reset)")
                else:
                    verdict, model = solve(vc, args.timeout)
                    print(f"{name}: {verdict} — " + {"unsat": "proved (mathematical integers, partial correctness)", "sat": "counterexample", "unknown": "not proved"}[verdict])
                    if model:
                        print(model)
                    failed |= verdict != "unsat"
            return int(failed)
        flags = set(filter(None, (v.strip() for v in getattr(args, "opt", "").split(","))))
        if flags - OPTIMIZATIONS:
            raise ValueError("unknown optimization: " + ", ".join(sorted(flags - OPTIMIZATIONS)))
        if command in {"compile", "run"}:
            path = compile_jvm(source, args.output, args.class_name, flags=flags, assertions=not args.no_assert, assumptions=args.assume, emit_java=args.emit_java)
            if command == "compile":
                print(path)
                return 0
            result = run_jvm(args.output, args.class_name, args.args, args.function)
            sys.stdout.write(result.stdout)
            sys.stderr.write(result.stderr)
            return result.returncode
        if command == "interp":
            module = checked_ir(source, flags=flags, assertions=not args.no_assert, assumptions=args.assume)
            functions = module["functions"]
            function = args.function
            if function is None:
                function = "main" if "main" in functions else next(iter(functions)) if len(functions) == 1 else None
            if function not in functions:
                raise ValueError("select a function with --function NAME" if function is None else f"unknown function {function}")
            params = functions[function]["params"]
            if len(args.args) != len(params):
                raise ValueError("wrong argument count")
            values = [_interp_argument(text, param["type"]) for text, param in zip(args.args, params)]
            result = execute(module, function, *values, assert_enabled=not args.no_assert, assume_enabled=args.assume)
            print(json.dumps(result[0] if len(result) == 1 else list(result) if result else None, ensure_ascii=False))
            return 0
        result = analyze_source(source)
        if not _report_diagnostics(result):
            return 1
        if command == "semantic":
            _dump_json(result.to_dict())
            return 0
        module = optimize(compile_ast(result.ast), flags)
        if command == "cfg":
            if args.dot:
                for name, fn in module["functions"].items():
                    print(cfg_dot(fn))
            else:
                _dump_json({n: build_cfg(fn) for n, fn in module["functions"].items()})
        else:
            print(format_ir(module))
        return 0
    except (ValueError, RuntimeError, OSError, KeyError, ArithmeticError, IndexError, AssertionError) as e:
        print(f"funny: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

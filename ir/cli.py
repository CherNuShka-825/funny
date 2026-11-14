from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from semantic.analyzer import analyze_source
from . import compile_ast, format_ir, build_cfg, cfg_dot, interference_graph, interference_dot, greedy_color, optimize
from .model import IRCompileError
from .optimize import OPTIMIZATIONS


def _save(path: Path, payload: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Funny HW4 IR/CFG/optimizations/liveness/coloring")
    ap.add_argument("source", nargs="?", type=Path, help="Funny source (default input mode)")
    ap.add_argument("--ast-json", type=Path, help="HW3 result JSON with ast and errors; no reparsing")
    ap.add_argument("--opt", default="", help="comma separated: const,algebraic,dce,cse; default off")
    ap.add_argument("--dump-ir", action="store_true")
    ap.add_argument("--dump-ir-opt", action="store_true")
    ap.add_argument("--json", type=Path, help="save before/after IR, CFG, graphs, colors, metrics")
    ap.add_argument("--cfg-dot", type=Path, help="base path: write <stem>_<function>.dot")
    ap.add_argument("--igraph-dot", type=Path, help="base path: write <stem>_<function>.dot")
    ap.add_argument("--registers", type=int, default=None, help="color threshold; report spills if exceeded")
    args = ap.parse_args(argv)
    if (args.source is None) == (args.ast_json is None):
        ap.error("supply exactly one input: source.funny or --ast-json FILE")
    opts = set(filter(None, (s.strip() for s in args.opt.split(","))))
    if opts - OPTIMIZATIONS:
        ap.error("unknown --opt: " + ", ".join(sorted(opts - OPTIMIZATIONS)))
    if args.registers is not None and args.registers < 1:
        ap.error("--registers must be >= 1")
    try:
        if args.ast_json is not None:
            data = json.loads(args.ast_json.read_text(encoding="utf-8"))
            if data.get("errors"):
                raise IRCompileError("HW3 AST contains errors; refusing IR generation")
            ast = data["ast"]
        else:
            checked = analyze_source(args.source.read_text(encoding="utf-8"))
            if checked.errors:
                raise IRCompileError("HW3 diagnostics:\n" + "\n".join(
                    f"{e.pos['line']}:{e.pos['column']} {e.phase}: {e.message}" for e in checked.errors))
            ast = checked.ast
        before = compile_ast(ast)
        after = optimize(before, opts)
        if args.dump_ir:
            print("=== IR BEFORE ===\n" + format_ir(before))
        if args.dump_ir_opt:
            print("=== IR AFTER ===\n" + format_ir(after))
        metrics = {}
        cfgs, graphs, colors = {}, {}, {}
        for name, fn in after["functions"].items():
            cfgs[name] = build_cfg(fn)
            graphs[name] = interference_graph(fn)
            colors[name] = greedy_color(graphs[name], args.registers)
            a, b = before["functions"][name]["instructions"], fn["instructions"]
            temp_count = lambda ins: len({d for x in ins for d in (
                x.get("dest", ""), *x.get("destinations", [])) if d.startswith("$t")})
            metrics[name] = {"instructions_before": len(a), "instructions_after": len(b),
                             "temporaries_before": temp_count(a), "temporaries_after": temp_count(b),
                             "colors": colors[name]["color_count"], "spills": colors[name]["spills"],
                             "blocks": len(cfgs[name]["blocks"])}
            for path, writer in ((args.cfg_dot, cfg_dot), (args.igraph_dot, interference_dot)):
                if path is not None:
                    _save(path.with_name(f"{path.stem}_{name}{path.suffix or '.dot'}"), writer(fn))
        payload = {"ir_before": before, "ir_after": after,
                   "cfg_after": cfgs, "interference_after": graphs,
                   "coloring_after": colors, "metrics": metrics, "opts": sorted(opts)}
        if args.json:
            _save(args.json, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"optimizations": sorted(opts), "metrics": metrics}, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"HW4: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

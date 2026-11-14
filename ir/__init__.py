from __future__ import annotations

from .model import IRCompileError, lower_ast, format_ir
from .cfg import build_cfg, cfg_dot, interference_graph, interference_dot, greedy_color, liveness
from .optimize import OPTIMIZATIONS, optimize
from .execute import execute


def compile_ast(annotated_ast: dict) -> dict:
    return lower_ast(annotated_ast)


def compile_source(source: str) -> dict:
    from semantic.analyzer import analyze_source
    result = analyze_source(source)
    if result.errors:
        msgs = [f"{e.phase} {e.pos['line']}:{e.pos['column']}: {e.message}" for e in result.errors]
        raise IRCompileError("cannot generate IR from invalid Funny:\n" + "\n".join(msgs))
    if result.ast is None:
        raise IRCompileError("HW3 produced no AST")
    return compile_ast(result.ast)


__all__ = ["IRCompileError", "compile_ast", "compile_source", "format_ir", "build_cfg", "cfg_dot",
           "interference_graph", "interference_dot", "greedy_color", "liveness", "optimize", "execute",
           "OPTIMIZATIONS"]

from typing import Any

AST = dict[str, Any]


def node(kind: str, pos: dict[str, int], **fields: Any) -> AST:
    return {"type": kind, "pos": pos, **fields}

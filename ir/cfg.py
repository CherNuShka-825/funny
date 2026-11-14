from __future__ import annotations

from .model import definitions, uses, fmt_instruction


def build_cfg(function: dict) -> dict:
    code = function["instructions"]
    if not code:
        return {"blocks": [], "entry": None}
    labels = {ins["label"]: n for n, ins in enumerate(code) if ins["op"] == "label"}
    leaders = {0} | set(labels.values())
    for idx, ins in enumerate(code):
        if ins["op"] in {"branch", "jump", "return"} and idx + 1 < len(code):
            leaders.add(idx + 1)
        if ins["op"] in {"branch", "jump"}:
            for target in ([ins["label"]] if ins["op"] == "jump" else [ins["true"], ins["false"]]):
                if target not in labels:
                    raise ValueError(f"missing IR label {target}")
                leaders.add(labels[target])
    starts = sorted(leaders)
    blocks = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(code)
        blocks.append({"id": f"B{i+1}", "start": start, "end": end,
                       "instructions": code[start:end], "successors": [], "predecessors": []})
    block_at = {offset: b["id"] for b in blocks for offset in range(b["start"], b["end"])}
    for idx, block in enumerate(blocks):
        last = block["instructions"][-1]
        if last["op"] == "branch":
            successors = [block_at[labels[last[k]]] for k in ("true", "false")]
        elif last["op"] == "jump":
            successors = [block_at[labels[last["label"]]]]
        elif last["op"] == "return":
            successors = []
        else:
            successors = [blocks[idx + 1]["id"]] if idx + 1 < len(blocks) else []
        block["successors"] = list(dict.fromkeys(successors))
    by_id = {b["id"]: b for b in blocks}
    for b in blocks:
        for dst in b["successors"]:
            by_id[dst]["predecessors"].append(b["id"])
    reachable = set()
    stack = [blocks[0]["id"]]
    while stack:
        bid = stack.pop()
        if bid in reachable:
            continue
        reachable.add(bid)
        stack.extend(by_id[bid]["successors"])
    for b in blocks:
        b["reachable"] = b["id"] in reachable
    return {"entry": blocks[0]["id"], "blocks": blocks}


def liveness(function: dict, cfg: dict | None = None) -> dict:
    cfg = cfg or build_cfg(function)
    blocks = cfg["blocks"]
    live_in = {b["id"]: set() for b in blocks}
    live_out = {b["id"]: set() for b in blocks}
    uses_blk, defs_blk = {}, {}
    for block in blocks:
        used, defined = set(), set()
        for ins in block["instructions"]:
            used.update(uses(ins) - defined)
            defined.update(definitions(ins))
        uses_blk[block["id"]], defs_blk[block["id"]] = used, defined
    changed = True
    while changed:
        changed = False
        for b in reversed(blocks):
            bid = b["id"]
            out = set().union(*(live_in[x] for x in b["successors"]))
            inn = uses_blk[bid] | (out - defs_blk[bid])
            if inn != live_in[bid] or out != live_out[bid]:
                live_in[bid], live_out[bid] = inn, out
                changed = True
    states = {}
    for b in blocks:
        current = set(live_out[b["id"]])
        for pos in range(b["end"] - 1, b["start"] - 1, -1):
            ins = function["instructions"][pos]
            after = set(current)
            current = uses(ins) | (current - definitions(ins))
            states[pos] = {"before": current, "after": after}
    return {"live_in": live_in, "live_out": live_out, "instructions": states}


def interference_graph(function: dict, cfg: dict | None = None) -> dict:
    cfg = cfg or build_cfg(function)
    analysis = liveness(function, cfg)
    names = set().union(*(definitions(ins) | uses(ins) for ins in function["instructions"]))
    edges = set()
    def clique(values):
        ordered = sorted(values)
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                edges.add((a, b))
    for state in analysis["instructions"].values():
        clique(state["before"])
        clique(state["after"])
    for pos, ins in enumerate(function["instructions"]):
        for dest in definitions(ins):
            for live in analysis["instructions"][pos]["after"]:
                if live != dest:
                    edges.add(tuple(sorted((dest, live))))
    adjacency = {n: set() for n in names}
    for a, b in edges:
        adjacency.setdefault(a, set()).add(b)
        adjacency.setdefault(b, set()).add(a)
    return {"nodes": sorted(adjacency), "edges": [list(e) for e in sorted(edges)],
            "adjacency": {name: sorted(adj) for name, adj in sorted(adjacency.items())},
            "liveness": {
                "blocks": {b["id"]: {"in": sorted(analysis["live_in"][b["id"]]),
                                       "out": sorted(analysis["live_out"][b["id"]])} for b in cfg["blocks"]},
                "instructions": {str(k): {t: sorted(v) for t, v in state.items()}
                                 for k, state in analysis["instructions"].items()},
            }}


def greedy_color(graph: dict, register_limit: int | None = None) -> dict:
    if register_limit is not None and register_limit < 1:
        raise ValueError("register limit must be positive")
    adj = graph["adjacency"]
    order = sorted(adj, key=lambda key: (-len(adj[key]), key))
    colors: dict[str, int] = {}
    for name in order:
        forbidden = {colors[n] for n in adj[name] if n in colors}
        colors[name] = next(c for c in range(1, len(adj) + 2) if c not in forbidden)
    spills = [name for name, col in colors.items() if register_limit is not None and col > register_limit]
    return {"colors": dict(sorted(colors.items())), "color_count": max(colors.values(), default=0),
            "register_limit": register_limit, "spills": sorted(spills)}


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def cfg_dot(function: dict) -> str:
    cfg = build_cfg(function)
    lines = [f'digraph "CFG_{_escape(function["name"])}" {{', "  node [shape=box];"]
    for b in cfg["blocks"]:
        caption = b["id"] + "\\n" + "\\n".join(_escape(fmt_instruction(i)) for i in b["instructions"])
        lines.append(f'  {b["id"]} [label="{caption}"];')
        for other in b["successors"]:
            lines.append(f'  {b["id"]} -> {other};')
    return "\n".join(lines + ["}", ""])


def interference_dot(function: dict) -> str:
    ig = interference_graph(function)
    lines = [f'graph "Interference_{_escape(function["name"])}" {{']
    lines.extend(f'  "{_escape(n)}";' for n in ig["nodes"])
    lines.extend(f'  "{_escape(a)}" -- "{_escape(b)}";' for a, b in ig["edges"])
    return "\n".join(lines + ["}", ""])

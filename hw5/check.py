from collections import deque
from model import GRAPHS, INITIAL, LABELS, PROPERTIES, EXPECTED, verify_model_files


def shortest_path(graph, start, goals, allowed=None):
    allowed = set(graph) if allowed is None else set(allowed)
    if start not in allowed:
        return None
    queue = deque([(start,)])
    visited = {start}
    while queue:
        path = queue.popleft()
        if path[-1] in goals:
            return path
        for target in graph[path[-1]]:
            if target in allowed and target not in visited:
                visited.add(target)
                queue.append(path + (target,))
    return None


def reachable(graph, start=INITIAL):
    return {s for s in graph if shortest_path(graph, start, {s}) is not None}


def eventually(graph, target, universal=False):
    current = set(target)
    history = [current]
    while True:
        pred = {s for s, edges in graph.items()
                if (all if universal else any)(t in current for t in edges)}
        new = current | pred
        if new == current:
            return current, history
        current = new
        history.append(current)


def lasso(graph, start, forbidden):
    allowed = set(graph) - set(forbidden)
    candidates = []
    for entry in sorted(allowed):
        prefix = shortest_path(graph, start, {entry}, allowed)
        if prefix is None:
            continue
        for nxt in graph[entry]:
            back = shortest_path(graph, nxt, {entry}, allowed)
            if back is not None:
                candidates.append((prefix, (entry,) + back))
    return min(candidates, key=lambda x: (len(x[0]) + len(x[1]), x)) if candidates else None


def analyze(graph):
    reach = reachable(graph)
    atom = {label: {s} for s, label in LABELS.items()}
    ef_ack, ef_ack_steps = eventually(graph, atom["ack"])
    af_ack, af_ack_steps = eventually(graph, atom["ack"], universal=True)
    ef_error, ef_error_steps = eventually(graph, atom["error"])
    bad1 = reach & atom["error"]
    bad2 = [(s, t) for s in sorted(reach & atom["idle"]) for t in graph[s] if t not in atom["req"]]
    bad3 = [(s, t) for s in sorted(reach & atom["ack"]) for t in graph[s] if t not in atom["idle"]]
    bad4 = (reach & atom["req"]) - af_ack
    values = (not bad1, not bad2, not bad3, not bad4, INITIAL in ef_ack, INITIAL in ef_error)
    evidence = {}
    if bad1:
        evidence["p1"] = shortest_path(graph, INITIAL, bad1)
    for name, edges in [("p2", bad2), ("p3", bad3)]:
        if edges:
            evidence[name] = min((shortest_path(graph, INITIAL, {s}) + (t,) for s, t in edges), key=len)
    if bad4:
        candidates = []
        for s in sorted(bad4):
            prefix = shortest_path(graph, INITIAL, {s})
            tail, cycle = lasso(graph, s, atom["ack"])
            candidates.append((prefix + tail[1:], cycle))
        evidence["p4"] = min(candidates, key=lambda x: len(x[0]) + len(x[1]))
    for name, goal, truth in [("p5", atom["ack"], ef_ack), ("p6", atom["error"], ef_error)]:
        evidence[name] = shortest_path(graph, INITIAL, goal) if INITIAL in truth else None
    return values, reach, (ef_ack_steps, af_ack_steps, ef_error_steps), evidence


def fmt_set(s):
    return "{" + ", ".join(sorted(s)) + "}"


def main():
    verify_model_files()
    print("Python: exact explicit-state check of HW5 formulas (not NuSMV)")
    for name, graph in GRAPHS.items():
        values, reach, steps, evidence = analyze(graph)
        assert values == EXPECTED[name], (name, values)
        print(f'\n[{name}] reachable={fmt_set(reach)}, edges={sum(len(graph[s]) for s in reach)}')
        for (prop, _, formula, _), value in zip(PROPERTIES, values):
            print(f'{prop} {formula}: {str(value).lower()}')
        for title, history in zip(("EF ack", "AF ack", "EF error"), steps):
            print(title + ": " + " -> ".join(map(fmt_set, history)) + " (fixed point)")
        for prop, detail in evidence.items():
            if prop == "p4":
                prefix, cycle = detail
                print(f'{prop} counterexample: {" -> ".join(prefix)}; loop: {" -> ".join(cycle)}')
            elif detail is None:
                print(f'{prop}: no witness; initial state outside the EF fixed point')
            else:
                print(f'{prop} {"witness" if prop in ("p5", "p6") else "counterexample"}: ' + " -> ".join(detail))


if __name__ == "__main__":
    main()

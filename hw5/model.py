from pathlib import Path

ROOT = Path(__file__).resolve().parent
INITIAL = "s0"
LABELS = {"s0": "idle", "s1": "req", "s2": "ack", "s3": "error"}
GRAPHS = {
    "base": {"s0": ("s1",), "s1": ("s1", "s2"), "s2": ("s0",), "s3": ("s3",)},
    "fixed": {"s0": ("s1",), "s1": ("s2",), "s2": ("s0",), "s3": ("s3",)},
    "bug": {"s0": ("s1", "s3"), "s1": ("s2",), "s2": ("s0",), "s3": ("s3",)},
}
PROPERTIES = (
    ("p1", "LTL", "G !error", "Ошибочное состояние недостижимо."),
    ("p2", "LTL", "G (idle -> X req)", "После idle на следующем шаге возникает запрос."),
    ("p3", "LTL", "G (ack -> X idle)", "После ответа система возвращается в idle."),
    ("p4", "LTL", "G (req -> F ack)", "Каждый запрос когда-нибудь получает ответ."),
    ("p5", "CTL", "EF ack", "Существует путь к ответу."),
    ("p6", "CTL", "EF error", "Существует путь к ошибке (диагностический запрос)."),
)
EXPECTED = {
    "base": (True, True, True, False, True, False),
    "fixed": (True, True, True, True, True, False),
    "bug": (False, False, True, True, True, True),
}


def smv_text(graph):
    lines = [
        "MODULE main", "VAR", "    state : {s0, s1, s2, s3};",
        "ASSIGN", "    init(state) := s0;", "    next(state) := case",
    ]
    for state, targets in graph.items():
        value = targets[0] if len(targets) == 1 else "{" + ", ".join(targets) + "}"
        lines.append(f'        state = {state} : {value};')
    lines += ["        TRUE : state;", "    esac;", "DEFINE"]
    for state, atom in LABELS.items():
        lines.append(f'    {atom} := state = {state};')
    for name, logic, formula, description in PROPERTIES:
        lines += ["", f'{logic}SPEC NAME {name} := {formula};']
    return '\n'.join(lines) + '\n'


def verify_model_files():
    for name, graph in GRAPHS.items():
        path = ROOT / "models" / f'{name}.smv'
        if path.read_text(encoding="utf-8") != smv_text(graph):
            raise ValueError(f'{path.name} отличается от графа в model.py')


if __name__ == "__main__":
    (ROOT / "models").mkdir(exist_ok=True)
    for name, graph in GRAPHS.items():
        (ROOT / "models" / f'{name}.smv').write_text(smv_text(graph), encoding="utf-8")

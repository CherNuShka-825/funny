import argparse
import csv
import re
import shutil
import subprocess
import sys
import time
from model import ROOT, GRAPHS, PROPERTIES, verify_model_files
from check import analyze


def main():
    parser = argparse.ArgumentParser(description="NuSMV: 3 модели × 6 свойств")
    parser.add_argument("--nusmv", default="NuSMV", help="путь к исполняемому NuSMV")
    args = parser.parse_args()
    verify_model_files()
    binary = shutil.which(args.nusmv)
    if binary is None:
        parser.exit(2, 'NuSMV не найден. Установите его (см. README.md) или укажите --nusmv.\n')
    logs = ROOT / "logs" / "nusmv"
    logs.mkdir(parents=True, exist_ok=True)
    rows = []
    banner = None
    ok = True
    for name, graph in GRAPHS.items():
        expected = analyze(graph)[0]
        for (prop, logic, formula, _), target in zip(PROPERTIES, expected):
            command = [binary, "-int", f'models/{name}.smv']
            commands = f'go\ncheck_{logic.lower()}spec -P {prop}\nquit\n'
            start = time.perf_counter()
            try:
                proc = subprocess.run(command, input=commands, text=True, encoding="utf-8", errors="replace",
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT, timeout=60)
                output = proc.stdout
                rc = proc.returncode
            except subprocess.TimeoutExpired as exc:
                output = exc.stdout or ""
                if isinstance(output, bytes):
                    output = output.decode("utf-8", errors="replace")
                output += '\nTIMEOUT\n'
                rc = -1
            elapsed = time.perf_counter() - start
            if banner is None:
                version = re.search(r'^.*NuSMV\s+[0-9][^\n]*', output, re.M | re.I)
                if version:
                    banner = version.group(0).strip()
            found = re.findall(r'--\s+specification\b[^\n]*?\bis\s+(true|false)\b', output, re.I)
            actual = found[0].lower() if rc == 0 and len(found) == 1 else "ERROR"
            match = actual == str(target).lower()
            ok &= match
            logfile = logs / f'{name}_{prop}.log'
            logfile.write_text(f'Command: {command!r}\nInput:\n{commands}\nExit code: {rc}\nWall time: {elapsed:.6f} s\n\n{output}', encoding="utf-8")
            rows.append((name, prop, formula, actual, str(target).lower(), f'{elapsed:.6f}', rc, match))
            print(f'{name:5} {prop}: {actual:5} ({elapsed:.4f} s) {"OK" if match else "MISMATCH"}')
    with (logs / "results.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["model", "property", "formula", "nusmv", "explicit_graph", "wall_seconds", "exit_code", "match"])
        writer.writerows(rows)
    summary = ["# Результаты NuSMV", "", f'Версия (из баннера): {banner or "см. исходные логи"}', "",
               "Режим: BDD, без BMC и -dynamic. Время — полное время процесса.", "",
               "| Модель | Свойство | NuSMV | Python | Время, с | Код | Совпало |",
               "|---|---|---|---|---:|---:|---|"]
    for name, prop, _, actual, expected, elapsed, rc, match in rows:
        summary.append(f'| {name} | {prop} | {actual} | {expected} | {elapsed} | {rc} | {match} |')
    summary += ["", "Все результаты совпали." if ok else "Есть ошибки или несовпадения; см. исходные логи."]
    (logs / "summary.md").write_text('\n'.join(summary) + '\n', encoding="utf-8")
    print(f'Логи: {logs}')
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

import argparse
import json
import sys
from pathlib import Path

from .analyzer import analyze_source


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Funny HW3 semantic checker (HW1 + HW2 + HW3)")
    inputs = ap.add_mutually_exclusive_group(required=True)
    inputs.add_argument("source", nargs="?", type=Path, help="Funny source file")
    inputs.add_argument("-c", "--code", metavar="TEXT", help="Funny source as a string")
    ap.add_argument("-o", "--output", type=Path, help="Save annotated AST and errors to JSON")
    args = ap.parse_args(argv)

    if args.code is not None:
        source = args.code
        source_name = "<code>"
    else:
        source_name = str(args.source)
        try:
            source = args.source.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"cannot read input: {exc}", file=sys.stderr)
            return 2

    result = analyze_source(source)
    payload = json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n"
    if args.output is not None:
        try:
            args.output.write_text(payload, encoding="utf-8")
        except OSError as exc:
            print(f"cannot write output: {exc}", file=sys.stderr)
            return 2
    else:
        print(payload, end="")
    for problem in result.errors:
        p = problem.pos
        print(f"{source_name}:{p['line']}:{p['column']}: {problem.phase}: {problem.message}", file=sys.stderr)
    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())

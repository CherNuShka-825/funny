import argparse
import json
import sys
from pathlib import Path

from .parser import parse_source


def main(argv: list[str] | None = None) -> int:
    argp = argparse.ArgumentParser(description="Funny HW2 LL(1) parser")

    inputs = argp.add_mutually_exclusive_group(required=True)
    inputs.add_argument("source", nargs="?", type=Path, help="Funny source text file")
    inputs.add_argument(
        "-c", "--code", metavar="TEXT", help="Funny source code as a string"
    )

    argp.add_argument("--output", "-o", type=Path, help="Write JSON result to a file")

    args = argp.parse_args(argv)

    if args.code is not None:
        source = args.code
        source_name = "<code>"
    else:
        source_name = str(args.source)
        try:
            with args.source.open("r", encoding="utf-8", newline="") as infile:
                source = infile.read()
        except OSError as error:
            print(f"cannot read input: {error}", file=sys.stderr)
            return 2

    result = parse_source(source)
    json_output = json.dumps(result.to_dict(), ensure_ascii=False, indent=2) + "\n"

    if args.output:
        args.output.write_text(json_output, encoding="utf-8")
    else:
        sys.stdout.write(json_output)

    for diag in result.errors:
        print(
            f"{source_name}:{diag.pos['line']}:{diag.pos['column']}: {diag.message}",
            file=sys.stderr,
        )

    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())

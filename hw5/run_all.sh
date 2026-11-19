#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p logs
python run.py --nusmv "${NUSMV:-NuSMV}"
./compare.sh
python check.py | tee logs/explicit_graph.log
python -m unittest discover -s tests -v 2>&1 | tee logs/tests.log
echo 'HW5: all checks complete; logs/nusmv/ and logs/ab/ contain summaries.'

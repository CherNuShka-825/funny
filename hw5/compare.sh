#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
cd -- "$(dirname -- "$0")"
ROOT="$PWD"
SPIN="${SPIN:-spin}"
NUSMV="${NUSMV:-NuSMV}"
for tool in "$SPIN" "$NUSMV" gcc /usr/bin/time; do
    command -v "$tool" >/dev/null || { echo "Tool not found: $tool" >&2; exit 2; }
done
mkdir -p "$ROOT/logs"
TMP=$(mktemp -d "$ROOT/logs/.ab.XXXXXX")
trap 'rm -rf -- "$TMP"' EXIT
OUT="$TMP/results"
mkdir -p "$OUT"
{
    "$SPIN" -V
    gcc --version
    uname -sm
    echo 'NuSMV: -int; go; check_ltlspec -P pN; quit (BDD, no -dynamic/-bmc)'
    echo 'Spin: -a; gcc -O2 -DNXT -DNOREDUCE; pan -a -N pN -w24 -m10000; no fairness, no bitstate'
    echo 'GNU time: %e seconds, %M KiB RSS; Spin generation/compilation excluded'
} > "$OUT/options.txt"
TABLE="$OUT/summary.md"
printf '| Model | Property | NuSMV | Spin | NuSMV sec | Spin sec | NuSMV KB | Spin KB |\n|---|---|---|---|---|---|---|---|\n' > "$TABLE"
failed=0
for model in base fixed bug; do
    WORK="$TMP/build/$model"
    DEST="$OUT/$model"
    mkdir -p "$WORK" "$DEST"
    cd "$WORK"
    cp "$ROOT/spin/$model.pml" .
    cp "$model.pml" "$DEST/"
    "$SPIN" -a "$model.pml" > "$DEST/generate.log" 2>&1 || { cat "$DEST/generate.log" >&2; exit 2; }
    gcc -O2 -DNXT -DNOREDUCE -o pan pan.c > "$DEST/compile.log" 2>&1 || { cat "$DEST/compile.log" >&2; exit 2; }
    for p in p1 p2 p3 p4; do
        printf 'go\ncheck_ltlspec -P %s\nquit\n' "$p" |
            /usr/bin/time -f '%e %M' -o "$DEST/nusmv_$p.time" \
            "$NUSMV" -int "$ROOT/models/$model.smv" > "$DEST/nusmv_$p.log" 2>&1
        rm -f -- "$model.pml.trail"
        /usr/bin/time -f '%e %M' -o "$DEST/spin_$p.time" \
            ./pan -a -N "$p" -w24 -m10000 > "$DEST/spin_$p.log" 2>&1
        read -r nt nm < "$DEST/nusmv_$p.time"
        read -r st sm < "$DEST/spin_$p.time"
        nr=$(sed -nE 's/.*specification .* is (true|false)[[:space:]]*$/\1/p' "$DEST/nusmv_$p.log")
        errors=$(sed -nE 's/.*errors: ([0-9]+).*/\1/p' "$DEST/spin_$p.log")
        if [[ "$nr" != true && "$nr" != false ]]; then
            echo "Missing NuSMV verdict: $model $p" >&2; exit 2
        fi
        if [[ ! "$errors" =~ ^[0-9]+$ ]] || ! grep -Fq 'Full statespace search' "$DEST/spin_$p.log"; then
            echo "Invalid Spin output: $model $p" >&2; exit 2
        fi
        if [[ "$errors" == 0 ]]; then
            if grep -Eiq 'Search not completed|max search depth too small|out of memory' "$DEST/spin_$p.log"; then
                echo "Incomplete Spin search: $model $p" >&2; exit 2
            fi
            sr=true
        else
            if [[ ! -s "$model.pml.trail" ]] || ! grep -Eq 'acceptance cycle|assertion violated' "$DEST/spin_$p.log"; then
                echo "Spin failed without an LTL counterexample: $model $p" >&2; exit 2
            fi
            sr=false
            cp "$model.pml.trail" "$DEST/spin_$p.trail"
            "$SPIN" -t -p -g "$model.pml" > "$DEST/spin_$p.trace.log" 2>&1
        fi
        printf '| %s | %s | %s | %s | %s | %s | %s | %s |\n' \
            "$model" "$p" "$nr" "$sr" "$nt" "$st" "$nm" "$sm" | tee -a "$TABLE"
        if [[ "$nr" != "$sr" ]]; then failed=1; fi
    done
done
cd "$ROOT"
if [[ -d "$ROOT/logs/ab" ]]; then mv "$ROOT/logs/ab" "$TMP/previous"; fi
mv "$OUT" "$ROOT/logs/ab"
if [[ "$failed" == 0 ]]; then echo 'All 12 A/B verdicts match.'; else echo 'A/B mismatch; see logs/ab.' >&2; fi
exit "$failed"

#!/usr/bin/env bash
# Test of .github/relecture/publier-avis.sh (plan 05.1-02, D-150, threat M2): the filter between
# the reviewer AI's final message and the pull-request comment. A fake `gh` records what would be
# published; gitleaks is the real binary (GITLEAKS, else PATH), so the secret case proves the
# real detection, plus a fake one for the failure path.
#
#   (a) ordinary review        -> published once, verdict kept
#   (b) a fake `ghp_` token    -> NOT published; replaced by the retained-review notice; no
#                                 token in the comment nor in the script's output
#   (c) no final `Avis : ...`  -> published with `Avis : à reprendre (format non respecté)`
#   (d) over 60 000 characters -> truncated, with a mention, under GitHub's comment limit
#   (e) the line `Relu au SHA <sha>` is appended (read by auto-accept, plan 06)
#   (f) gitleaks missing or failing -> nothing published, exit 1 (fail closed)
#   (g) bad arguments (PR number, sha) -> exit 2, nothing published
#
# Needs bash, gitleaks 8.x. Every value here is invented.
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
script="$(cd "$here/.." && pwd)/publier-avis.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failures=0
ok() { echo "ok   $1"; }
fail() { echo "FAIL $1"; failures=$((failures + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else fail "$1: expected exit $2, got $3"; fi; }
yes_() { if "${@:2}"; then ok "$1"; else fail "$1"; fi; }
no_() { if "${@:2}"; then fail "$1"; else ok "$1"; fi; }

gitleaks_bin="${GITLEAKS:-$(command -v gitleaks || true)}"
[ -n "$gitleaks_bin" ] || { echo "gitleaks not found (GITLEAKS or PATH)"; exit 2; }

SHA="0123456789abcdef0123456789abcdef01234567"
mkdir -p "$work/bin"
# Fake gh: records each `gh pr comment <n> --body-file <f>` call and the body it would post.
cat >"$work/bin/gh" <<EOF
#!/usr/bin/env bash
n=\$(( \$(ls "$work"/posted-* 2>/dev/null | wc -l) + 1 ))
printf '%s\n' "\$*" >"$work/call-\$n"
while [ \$# -gt 0 ]; do
  if [ "\$1" = --body-file ]; then cp "\$2" "$work/posted-\$n"; fi
  shift
done
EOF
chmod +x "$work/bin/gh"
cat >"$work/bin/gitleaks-broken" <<'EOF'
#!/usr/bin/env bash
echo "boom" >&2; exit 126
EOF
chmod +x "$work/bin/gitleaks-broken"

publish() { # <case> <review file> [<pr> [<sha> [<gitleaks>]]]
  rm -f "$work"/posted-* "$work"/call-*
  PATH="$work/bin:$PATH" GITLEAKS_BIN="${5:-$gitleaks_bin}" RELECTURE_MODELE="codex-test 0.0" \
    bash "$script" "$2" "${3:-42}" "${4:-$SHA}" >"$work/$1.out" 2>&1
}
posted_count() { ls "$work"/posted-* 2>/dev/null | wc -l | tr -d ' '; }
body() { cat "$work/posted-1"; }

# --- (a) ordinary review --------------------------------------------------------------------------
printf 'Le test ajouté échoue sans la correction (sortie rouge citée).\nPérimètre respecté.\n\nAvis : fusionnable\n' >"$work/a.md"
publish a "$work/a.md"
check "(a) exit 0" 0 $?
yes_ "(a) published exactly once" test "$(posted_count)" = 1
yes_ "(a) on PR 42" grep -q "pr comment 42" "$work/call-1"
yes_ "(a) review text kept" grep -q "Périmètre respecté." "$work/posted-1"
yes_ "(a) verdict line kept" grep -qx "Avis : fusionnable" "$work/posted-1"
yes_ "(a) one verdict line only" test "$(grep -c '^Avis : ' "$work/posted-1")" = 1
yes_ "(a) output names the verdict" grep -q "AVIS_PUBLIE pr=42 sha=$SHA verdict=fusionnable" "$work/a.out"

# --- (e) the reviewed sha line -------------------------------------------------------------------------
yes_ "(e) Relu au SHA line" grep -q "^Relu au SHA $SHA" "$work/posted-1"
yes_ "(e) model named" grep -q "codex-test 0.0" "$work/posted-1"

# --- (b) a token in the review: retained ------------------------------------------------------------------
token="ghp_$(printf 'Zq7Xk2Lm9Pw4Rt6Yv8Bn3Hc5Jd1Fg0Sa2Ke4Ux')"
printf 'Le diff ajoute une clé : %s\n\nAvis : à reprendre\n' "$token" >"$work/b.md"
publish b "$work/b.md"
check "(b) exit 0 (notice published)" 0 $?
yes_ "(b) one comment" test "$(posted_count)" = 1
no_ "(b) token absent from the comment" grep -q "$token" "$work/posted-1"
no_ "(b) token absent from the output" grep -q "$token" "$work/b.out"
yes_ "(b) retained notice" grep -q "Avis retenu : motif de secret détecté dans la sortie de la relectrice" "$work/posted-1"
yes_ "(b) verdict forced to à reprendre" grep -qx "Avis : à reprendre" "$work/posted-1"
yes_ "(b) still bound to the sha" grep -q "^Relu au SHA $SHA" "$work/posted-1"
yes_ "(b) output says retained" grep -q "AVIS_RETENU pr=42 sha=$SHA motif=secret" "$work/b.out"

# --- (c) no final verdict line ------------------------------------------------------------------------------
printf 'Avis : fusionnable\nmais je continue à écrire après le verdict.\n' >"$work/c.md"
publish c "$work/c.md"
check "(c) exit 0" 0 $?
yes_ "(c) format verdict appended" grep -qx "Avis : à reprendre (format non respecté)" "$work/posted-1"
last_verdict="$(grep '^Avis : ' "$work/posted-1" | tail -n 1)"
yes_ "(c) the last verdict line is the format one" test "$last_verdict" = "Avis : à reprendre (format non respecté)"
: >"$work/empty.md"
publish c2 "$work/empty.md"
check "(c) empty review: exit 0" 0 $?
yes_ "(c) empty review: format verdict" grep -qx "Avis : à reprendre (format non respecté)" "$work/posted-1"
printf 'Analyse.\r\nAvis : à refuser  \r\n\r\n' >"$work/crlf.md"
publish c3 "$work/crlf.md"
yes_ "(c) CRLF and trailing blanks tolerated" grep -qx "Avis : à refuser" "$work/posted-1"

# --- (d) over 60 000 characters -------------------------------------------------------------------------------
# "ab\n" (3 bytes), then lines of 100 "é" (201 bytes): byte 60 000 falls inside an "é".
e100="$(printf 'é%.0s' $(seq 1 100))"
{ printf 'ab\n'; for _ in $(seq 1 400); do printf '%s\n' "$e100"; done; printf '\nAvis : à reprendre\n'; } >"$work/d.md"
publish d "$work/d.md"
check "(d) exit 0" 0 $?
size="$(wc -c <"$work/posted-1" | tr -d ' ')"
yes_ "(d) comment under 65 000 bytes ($size)" test "$size" -lt 65000
yes_ "(d) truncation mentioned" grep -q "avis tronqué" "$work/posted-1"
yes_ "(d) verdict kept after truncation" grep -qx "Avis : à reprendre" "$work/posted-1"
valid_utf8() { iconv -f UTF-8 -t UTF-8 <"$1" >/dev/null 2>&1; }
yes_ "(d) valid UTF-8" valid_utf8 "$work/posted-1"

# --- (f) gitleaks unavailable or failing: fail closed -------------------------------------------------------------
publish f1 "$work/a.md" 42 "$SHA" "$work/bin/gitleaks-broken"
check "(f) failing gitleaks: exit 1" 1 $?
yes_ "(f) failing gitleaks: nothing published" test "$(posted_count)" = 0
publish f2 "$work/a.md" 42 "$SHA" "$work/absent-gitleaks"
check "(f) missing gitleaks: exit 1" 1 $?
yes_ "(f) missing gitleaks: nothing published" test "$(posted_count)" = 0

# --- (g) bad arguments --------------------------------------------------------------------------------------------
publish g1 "$work/a.md" "42; rm -rf /" "$SHA"
check "(g) PR number not numeric: exit 2" 2 $?
publish g2 "$work/a.md" 42 "main"
check "(g) sha not 40 hex: exit 2" 2 $?
publish g3 "$work/absent.md" 42 "$SHA"
check "(g) review file missing: exit 0, format verdict" 0 $?
yes_ "(g) review file missing: published as format failure" grep -qx "Avis : à reprendre (format non respecté)" "$work/posted-1"

if [ "$failures" -eq 0 ]; then echo "PUBLIER_AVIS_TESTS_OK"; else echo "PUBLIER_AVIS_TESTS_FAILED $failures"; exit 1; fi

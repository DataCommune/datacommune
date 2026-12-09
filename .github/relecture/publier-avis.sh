#!/usr/bin/env bash
# Publish the reviewer AI's final message as a pull-request comment (plan 05.1-02, D-150,
# threat M2). Runs in the `publier` job of relecture-ia.yml, from the BASE commit of the pull
# request (never from the pull request itself), with a token that may only write comments.
#
#   bash .github/relecture/publier-avis.sh <review file> <pull request number> <head sha>
#
# The AI's text is data from a model that read attacker-controllable content, so before anything
# is posted:
#   1. gitleaks (default rules, isolated directory, GITLEAKS_BIN else PATH) scans the raw text.
#      A finding -> the text is NOT published; a fixed notice is, with `Avis : à reprendre`.
#      gitleaks missing or failing -> nothing is published, exit 1 (fail closed).
#   2. The last non-blank line must be exactly `Avis : fusionnable | à reprendre | à refuser`;
#      otherwise `Avis : à reprendre (format non respecté)` is appended. Earlier lines that look
#      like a verdict or a reviewed-sha line are quoted (`> `), so the comment carries one of each.
#   3. Over 60 000 bytes, the text is cut (on a character boundary) with a mention; GitHub
#      refuses comments over 65 536 characters.
#   4. The trailer `Relu au SHA <head sha> · relectrice : <model> · workflow relecture-ia` binds
#      the review to the commit it read (auto-accept checks it, plan 06).
# Output: `AVIS_PUBLIE pr=<n> sha=<sha> verdict=<v>` or `AVIS_RETENU pr=<n> sha=<sha> motif=secret`,
# or `AVIS_ECHEC <motive>` (exit 1); bad arguments exit 2. The review text is never echoed.
# Environment: GH_TOKEN and GH_REPO for `gh`; RELECTURE_MODELE (optional) names the model.
set -euo pipefail

[ "$#" -eq 3 ] || { echo "usage: $0 <review file> <pr number> <head sha>" >&2; exit 2; }
review="$1" pr="$2" sha="$3"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "AVIS_REFUS pr_invalide" >&2; exit 2; }
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "AVIS_REFUS sha_invalide" >&2; exit 2; }

max_bytes=60000
gitleaks="${GITLEAKS_BIN:-$(command -v gitleaks || true)}"
model="$(printf '%s' "${RELECTURE_MODELE:-modèle non relevé}" | tr -d '\r\n' | cut -c1-80)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# Raw text, line endings normalised, trailing blanks dropped on each line.
if [ -f "$review" ]; then tr -d '\r' <"$review"; fi | sed -e 's/[[:space:]]*$//' >"$work/raw.md"

# 1. Secret scan of the raw text, on its own, with gitleaks' default rules (no allowlist of
#    this repository applies to a review). Exit 1 = finding; anything but 0/1 = no verdict.
mkdir "$work/scan"
cp "$work/raw.md" "$work/scan/avis.md"
[ -n "$gitleaks" ] || { echo "AVIS_ECHEC gitleaks_absent"; exit 1; }
scan=0
env -u GITLEAKS_CONFIG -u GITLEAKS_CONFIG_TOML "$gitleaks" dir "$work/scan" \
  --no-banner --redact --exit-code 1 --log-level error >/dev/null 2>&1 || scan=$?
case "$scan" in
  0) leak=0 ;;
  1) leak=1 ;;
  *) echo "AVIS_ECHEC gitleaks_erreur code=$scan"; exit 1 ;;
esac

format_failure="Avis : à reprendre (format non respecté)"
if [ "$leak" -eq 1 ]; then
  printf '%s\n' "Avis retenu : motif de secret détecté dans la sortie de la relectrice." \
    "Le texte de l'avis n'est pas publié. Lire le diff à la main ; une nouvelle poussée relance la relecture." \
    >"$work/body.md"
  verdict="Avis : à reprendre"
else
  # 2. The verdict is the last non-blank line, or the format failure.
  last_line="$(grep -n . "$work/raw.md" | tail -n 1 | cut -d: -f1 || true)"
  last="$( [ -z "$last_line" ] || sed -n "${last_line}p" "$work/raw.md")"
  case "$last" in
    "Avis : fusionnable" | "Avis : à reprendre" | "Avis : à refuser")
      verdict="$last"
      head -n "$((last_line - 1))" "$work/raw.md" >"$work/text.md"
      ;;
    *)
      verdict="$format_failure"
      cp "$work/raw.md" "$work/text.md"
      ;;
  esac
  [ -n "$(tr -d '[:space:]' <"$work/text.md")" ] || printf "(la relectrice n'a rendu aucun texte)\n" >"$work/text.md"
  sed -e 's/^Avis : />> Avis : /' -e 's/^Relu au SHA />> Relu au SHA /' "$work/text.md" >"$work/quoted.md"

  # 3. Size: cut on bytes, then drop a split multi-byte character.
  total="$(wc -c <"$work/quoted.md" | tr -d ' ')"
  if [ "$total" -gt "$max_bytes" ]; then
    head -c "$max_bytes" "$work/quoted.md" | iconv -f UTF-8 -t UTF-8 -c >"$work/body.md" || true
    printf '\n\n… (avis tronqué : %s octets au total, les %s premiers sont publiés)\n' "$total" "$max_bytes" >>"$work/body.md"
  else
    cp "$work/quoted.md" "$work/body.md"
  fi
fi

# 4. Verdict, then the trailer that binds the review to the commit it read.
{
  sed -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$work/body.md"
  printf '\n%s\n\n---\nRelu au SHA %s · relectrice : %s · workflow relecture-ia\n' "$verdict" "$sha" "$model"
} >"$work/comment.md"

gh pr comment "$pr" --body-file "$work/comment.md" >/dev/null || { echo "AVIS_ECHEC publication"; exit 1; }
if [ "$leak" -eq 1 ]; then
  echo "AVIS_RETENU pr=$pr sha=$sha motif=secret"
else
  echo "AVIS_PUBLIE pr=$pr sha=$sha verdict=${verdict#Avis : }"
fi

#!/usr/bin/env python3
"""Measure the figures the public documents quote, and keep them honest (VIT-05).

The README says « plus de 5 900 tests », never an exact value that goes stale at
the next commit (D-08 of phase 4.13). Each figure it quotes comes from this
command, and the guard below fails the day a figure no longer tells the truth.

Same spirit as scripts/doc-code-ratio.py: read-only, standard library only,
readable output. Only the tracked tree counts: the file list comes from
`git ls-files`, the contents from the index (`git cat-file --batch`), so an
untracked or unstaged file never moves a figure.

Usage:
  mesures-depot.py
      Prints every measure as JSON, each key with its value and its method in
      one sentence, then a last line `MESURES at <short sha>`.

  mesures-depot.py --verifier README.md docs/*.md
      Checks every figure tagged `<!-- mesure:<clé> -->5 900<!-- /mesure -->`:
      the key must exist, the figure must be at most the measure and at least
      90 % of it (D-08). Prints `MESURE_FAUSSE <fichier>:<ligne> <clé>
      affiché=<a> mesuré=<m>` (or MESURE_INCONNUE, MESURE_ILLISIBLE) per bad
      figure, then `MESURES_VERIFIEES <n>`; exits 1 on any bad figure. A file
      argument that does not exist (a glob the shell left unexpanded) is
      reported `MESURES absent <motif>` and skipped.

  mesures-depot.py --liens README.md docs/*.md [--en-ligne]
      Checks every relative Markdown link (images and reference definitions
      included, code ignored): the path must be tracked (`git ls-files`), must
      not fall under a path the public export leaves out (read in
      scripts/public-paths.sh, never copied here), and an anchor must name a
      heading of the target by GitHub's slug rule. Prints LIEN_CASSE,
      LIEN_PRIVE or ANCRE_ABSENTE per bad link, then `LIENS_VERIFIES <n>`;
      exits 1 on any bad link. Absolute links are skipped unless --en-ligne
      (HEAD request, 10 s timeout): a manual check before publication, never
      run in CI.
"""

from __future__ import annotations

import argparse
import ast
import json
import posixpath
import re
import shlex
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

CATALOG_PATH = "api/backend/app/common/source_catalog.py"
SCOPE_PATH = "api/backend/app/scope/model.py"
REGISTRY_MODULE = "app.etl.registry"
REGISTRY_PATH = "api/backend/app/etl/registry.py"
DECISIONS_PATH = "docs/DECISIONS.md"
MIGRATIONS_DIR = "api/backend/migrations/versions/"
SITE_TEST_SUFFIXES = (".test.ts", ".test.js", ".test.mjs")

# A decision is defined where its id opens a table row, a heading or a bullet;
# anywhere else it is only cited.
DECISION_TITLE = re.compile(r"^\s*(?:\|\s*|#+\s*|[-*]\s+)\**(D-\d+)\b")

# A figure quoted by a document: <!-- mesure:tests_python -->5 900<!-- /mesure -->
MEASURE_TAG = re.compile(
    r"<!--\s*mesure:([A-Za-z0-9_]+)\s*-->(.*?)<!--\s*/mesure\s*-->"
)
OPENING_TAG = re.compile(r"<!--\s*mesure:")
# French typography groups thousands with a space, often no-break or narrow.
NUMBER_SPACES = (" ", "\u00a0", "\u202f", "\u2009")

PUBLIC_PATHS = "scripts/public-paths.sh"
# [text](target "title") and ![alt](target), the text holding one level of brackets.
INLINE_LINK = re.compile(
    r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*(<[^>]*>|[^)\s]+)"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)"
)
REFERENCE_LINK = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]*>|\S+)")
INLINE_CODE = re.compile(r"(`+)(?:.+?)\1")
HTML_ID = re.compile(r"<[a-zA-Z][^>]*\s(?:id|name)=[\"']([^\"']+)[\"']")


def git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True)
    return result.stdout.decode("utf-8", errors="replace")


class Tree:
    """The tracked tree: paths from the index, contents read from the index."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.blobs: dict[str, str] = {}
        for record in git("ls-files", "-s", "-z", cwd=root).split("\0"):
            if not record:
                continue
            meta, _, path = record.partition("\t")
            mode, blob, _stage = meta.split()
            if mode != "160000":  # a submodule pointer has no content here
                self.blobs[path] = blob
        self.paths = sorted(self.blobs)

    def read(self, paths: Iterable[str]) -> dict[str, str]:
        wanted = [path for path in paths if path in self.blobs]
        if not wanted:
            return {}
        stdin = "".join(f"{self.blobs[path]}\n" for path in wanted).encode()
        output = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=self.root,
            input=stdin,
            capture_output=True,
            check=True,
        ).stdout
        contents: dict[str, str] = {}
        offset = 0
        for path in wanted:
            header_end = output.index(b"\n", offset)
            size = int(output[offset:header_end].split()[2])
            start = header_end + 1
            contents[path] = output[start : start + size].decode(
                "utf-8", errors="replace"
            )
            offset = start + size + 1  # the blob is followed by a newline
        return contents


def non_empty_lines(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip())


def parse(source: str) -> ast.Module | None:
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def literal_keys(source: str | None, name: str) -> set[str] | None:
    """String keys or members of the module-level literal assigned to `name`."""
    module = parse(source) if source is not None else None
    if module is None:
        return None
    for node in module.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if not any(isinstance(t, ast.Name) and t.id == name for t in targets):
            continue
        if isinstance(value, ast.Call) and value.args:  # frozenset({...})
            value = value.args[0]
        if isinstance(value, ast.Dict):
            items = value.keys
        elif isinstance(value, (ast.Set, ast.List, ast.Tuple)):
            items = value.elts
        else:
            return None
        if not all(
            isinstance(k, ast.Constant) and isinstance(k.value, str) for k in items
        ):
            return None
        return {k.value for k in items}  # type: ignore[union-attr]
    return None


def count_test_functions(sources: Iterable[str]) -> int:
    total = 0
    for source in sources:
        module = parse(source)
        if module is None:
            continue
        total += sum(
            1
            for node in ast.walk(module)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
        )
    return total


def count_registrations(source: str) -> int:
    """Pipelines registered at import time in the ETL registry by one module."""
    module = parse(source)
    if module is None:
        return 0
    imported = {
        alias.asname or alias.name
        for node in module.body
        if isinstance(node, ast.ImportFrom) and node.module == REGISTRY_MODULE
        for alias in node.names
    }
    count = 0
    for node in module.body:
        if (
            "registry" in imported
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "register"
            and isinstance(node.value.func.value, ast.Name)
            and node.value.func.value.id == "registry"
        ):
            count += 1
        if "register_pipeline" in imported and isinstance(node, ast.ClassDef):
            count += sum(
                1
                for decorator in node.decorator_list
                if isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Name)
                and decorator.func.id == "register_pipeline"
            )
    return count


def measure(tree: Tree) -> dict[str, dict[str, object]]:
    paths = tree.paths
    py_files = [p for p in paths if p.endswith(".py")]
    api_py = [p for p in py_files if p.startswith("api/")]
    app_py = [
        p for p in py_files if p.startswith("api/backend/app/") and p != REGISTRY_PATH
    ]
    ts_files = [p for p in paths if p.endswith(".ts")]
    svelte_files = [p for p in paths if p.endswith(".svelte")]
    contents = tree.read({*py_files, *ts_files, *svelte_files, DECISIONS_PATH})

    def entry(value: object, method: str) -> dict[str, object]:
        return {"valeur": value, "methode": method}

    catalog = literal_keys(contents.get(CATALOG_PATH), "DATASET_CATALOG")
    excluded = literal_keys(contents.get(SCOPE_PATH), "SCOPE_EXCLUDED_KEYS")
    if catalog is None or excluded is None:
        sources = entry(
            None,
            f"catalogue introuvable ou non littéral ({CATALOG_PATH} DATASET_CATALOG, "
            f"{SCOPE_PATH} SCOPE_EXCLUDED_KEYS) : pas de compte sans base de données.",
        )
    else:
        sources = entry(
            len(catalog - excluded),
            f"Clés de DATASET_CATALOG ({CATALOG_PATH}) moins SCOPE_EXCLUDED_KEYS "
            f"({SCOPE_PATH}) : les jeux qu'affiche et compte la page publique /datasets, "
            "sans les lignes de métadonnées hors catalogue qu'elle écarte.",
        )

    migrations = [
        p
        for p in py_files
        if p.startswith(MIGRATIONS_DIR)
        and "/" not in p[len(MIGRATIONS_DIR) :]
        and not p.endswith("/__init__.py")
    ]
    python_tests = [
        p
        for p in api_py
        if PurePosixPath(p).name.startswith("test_") or p.endswith("_test.py")
    ]
    site_tests = [
        p for p in paths if p.startswith("frontend/") and p.endswith(SITE_TEST_SUFFIXES)
    ]
    browser_tests = [
        p for p in paths if p.startswith("frontend/") and p.endswith(".spec.ts")
    ]
    workflows = [
        p
        for p in paths
        if p.startswith(".github/workflows/")
        and "/" not in p[len(".github/workflows/") :]
        and p.endswith((".yml", ".yaml"))
    ]
    decisions = {
        match.group(1)
        for line in contents.get(DECISIONS_PATH, "").splitlines()
        if (match := DECISION_TITLE.match(line))
    }

    return {
        "sources_servies": sources,
        "migrations": entry(
            len(migrations),
            f"Fichiers .py de {MIGRATIONS_DIR} (sans __init__.py ni sous-dossier).",
        ),
        "tests_python": entry(
            count_test_functions(contents[p] for p in api_py),
            "Fonctions def test_ et async def test_ des fichiers .py sous api/, lues par "
            "l'arbre syntaxique (une fonction écrite dans une chaîne ne compte pas) ; "
            "chaque fonction compte une fois, sans ses cas paramétrés.",
        ),
        "fichiers_tests_python": entry(
            len(python_tests), "Fichiers test_*.py et *_test.py sous api/."
        ),
        "fichiers_tests_site": entry(
            len(site_tests),
            "Fichiers *.test.ts, *.test.js et *.test.mjs sous frontend/.",
        ),
        "fichiers_tests_navigateur": entry(
            len(browser_tests), "Fichiers *.spec.ts (Playwright) sous frontend/."
        ),
        "workflows": entry(
            len(workflows), "Fichiers .yml et .yaml de .github/workflows/."
        ),
        "decisions": entry(
            len(decisions),
            f"Identifiants D-xx distincts qui ouvrent une ligne de tableau, un titre ou une "
            f"puce de {DECISIONS_PATH} (une simple citation ne compte pas).",
        ),
        "modules_import": entry(
            sum(count_registrations(contents[p]) for p in app_py),
            f"Pipelines enregistrés à l'import dans le registre ETL ({REGISTRY_PATH}) : "
            "appels registry.register(...) et décorateurs @register_pipeline(...) au niveau "
            "module des fichiers de api/backend/app/ qui importent app.etl.registry.",
        ),
        "lignes_python": entry(
            sum(non_empty_lines(contents[p]) for p in py_files),
            "Lignes non vides des fichiers .py suivis.",
        ),
        "lignes_typescript": entry(
            sum(non_empty_lines(contents[p]) for p in ts_files),
            "Lignes non vides des fichiers .ts suivis.",
        ),
        "lignes_svelte": entry(
            sum(non_empty_lines(contents[p]) for p in svelte_files),
            "Lignes non vides des fichiers .svelte suivis.",
        ),
    }


def read_number(shown: str) -> int | None:
    digits = shown.strip()
    for space in NUMBER_SPACES:
        digits = digits.replace(space, "")
    return int(digits) if digits.isascii() and digits.isdigit() else None


def verify(files: list[str], values: dict[str, dict[str, object]]) -> int:
    """Check every tagged figure: known key, shown <= measured >= 0.9 x measured."""
    checked = 0
    failures = 0
    for name in files:
        path = Path(name)
        if not path.is_file():
            # An unexpanded shell glob (`docs/recits/*.md` before the file exists).
            print(f"MESURES absent {name}")
            continue
        shown_name = name.replace("\\", "/")
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            tags = list(MEASURE_TAG.finditer(line))
            if len(OPENING_TAG.findall(line)) != len(tags):
                print(f"MESURE_ILLISIBLE {shown_name}:{lineno} balise sans fermeture")
                failures += 1
            for tag in tags:
                key, shown = tag.group(1), tag.group(2)
                where = f"{shown_name}:{lineno} {key}"
                if key not in values:
                    print(f"MESURE_INCONNUE {where}")
                    failures += 1
                    continue
                number = read_number(shown)
                if number is None:
                    print(f"MESURE_ILLISIBLE {where} affiché={shown!r}")
                    failures += 1
                    continue
                measured = values[key]["valeur"]
                if not isinstance(measured, int):
                    print(f"MESURE_FAUSSE {where} affiché={number} mesuré=inconnu")
                    failures += 1
                    continue
                # D-08: at most the measure, at least 90 % of it (integers, no rounding).
                if number > measured or 10 * number < 9 * measured:
                    print(f"MESURE_FAUSSE {where} affiché={number} mesuré={measured}")
                    failures += 1
                    continue
                checked += 1
    print(f"MESURES_VERIFIEES {checked}")
    return 1 if failures else 0


# --- Links ------------------------------------------------------------------


def glob_regex(pattern: str) -> re.Pattern[str]:
    """A git `:(glob)` pathspec as a regex: `**` crosses directories, `*` does not."""
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out))


def shell_array(source: str, name: str) -> list[str]:
    match = re.search(rf"^{name}=\((.*?)\)", source, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f"{name} introuvable dans {PUBLIC_PATHS}")
    return shlex.split(match.group(1), comments=True)


class PrivatePaths:
    """What the public export leaves out, read in scripts/public-paths.sh (one list)."""

    def __init__(self, root: Path) -> None:
        source = (root / PUBLIC_PATHS).read_text(encoding="utf-8")
        self.excludes = [glob_regex(p) for p in shell_array(source, "public_excludes")]
        self.forbidden = shell_array(source, "public_forbidden_paths")

    def covers(self, path: str) -> bool:
        if any(path == p or path.startswith(f"{p}/") for p in self.forbidden):
            return True
        return any(r.fullmatch(path) or r.fullmatch(f"{path}/") for r in self.excludes)


def github_slug(text: str) -> str:
    """The anchor GitHub gives a heading: rendered text, lowercased, punctuation
    dropped, each space a hyphen (two spaces around a dash give two hyphens)."""
    text = re.sub(
        r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text
    )  # links and images: their text
    text = re.sub(r"<[^>]+>", "", text).replace("`", "")
    text = text.replace("*", "").replace("~", "").strip().lower()
    kept = (c for c in text if c in " -_" or unicodedata.category(c)[0] in "LNM")
    return "".join(kept).replace(" ", "-")


def markdown_lines(text: str) -> Iterable[tuple[int, str, str]]:
    """Lines outside fenced code blocks: number, raw text, text with code spans blanked."""
    fence: str | None = None
    for lineno, line in enumerate(text.splitlines(), start=1):
        opening = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence is not None:
            if (
                opening
                and opening.group(1)[0] == fence[0]
                and len(opening.group(1)) >= len(fence)
            ):
                fence = None
            continue
        if opening:
            fence = opening.group(1)
            continue
        yield lineno, line, INLINE_CODE.sub(lambda m: " " * len(m.group(0)), line)


def anchors_of(text: str) -> set[str]:
    anchors: set[str] = set()
    seen: dict[str, int] = {}
    previous = ""
    for _lineno, line, _blanked in markdown_lines(text):
        heading = None
        atx = re.match(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
        if atx:
            heading = atx.group(1)
        elif re.match(r"^\s{0,3}(=+|-+)\s*$", line) and previous.strip():
            if not re.match(r"^\s*([|>#*+-]|\d+\.)", previous):
                heading = previous.strip()
        if heading is not None:
            slug = github_slug(heading)
            count = seen.get(slug, 0)
            seen[slug] = count + 1
            anchors.add(slug if count == 0 else f"{slug}-{count}")
        anchors.update(HTML_ID.findall(line))
        previous = line
    return anchors


def check_online(url: str) -> str | None:
    """None when the URL answers below 400, else the status or the error."""
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(
            url, method=method, headers={"User-Agent": "mesures-depot (link check)"}
        )
        try:
            with urllib.request.urlopen(request, timeout=10):
                return None
        except urllib.error.HTTPError as error:
            if error.code == 405 and method == "HEAD":
                continue  # some servers refuse HEAD only
            return str(error.code)
        except (urllib.error.URLError, OSError) as error:
            return f"erreur:{type(error).__name__}"
    return None


def check_links(files: list[str], root: Path, tracked: set[str], online: bool) -> int:
    try:
        private = PrivatePaths(root)
    except (OSError, ValueError) as error:
        print(f"LIENS fail: {error}", file=sys.stderr)
        return 2
    directories = {str(PurePosixPath(p).parent) for p in tracked}
    directories |= {str(parent) for p in tracked for parent in PurePosixPath(p).parents}
    resolved_root = root.resolve()
    checked = 0
    problems = 0
    anchors_cache: dict[str, set[str]] = {}

    def anchors(rel: str) -> set[str]:
        if rel not in anchors_cache:
            anchors_cache[rel] = anchors_of((root / rel).read_text(encoding="utf-8"))
        return anchors_cache[rel]

    for name in files:
        path = Path(name)
        if not path.is_file():
            # An unexpanded shell glob (`docs/recits/*.md` before the file exists).
            print(f"LIENS absent {name}")
            continue
        shown_name = name.replace("\\", "/")
        source = path.resolve().relative_to(resolved_root).as_posix()
        text = path.read_text(encoding="utf-8")
        for lineno, _raw, line in markdown_lines(text):
            targets = [m.group(1) for m in INLINE_LINK.finditer(line)]
            targets += [m.group(1) for m in REFERENCE_LINK.finditer(line)]
            for raw in targets:
                target = raw[1:-1] if raw.startswith("<") and raw.endswith(">") else raw
                where = f"{shown_name}:{lineno} {target}"
                if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target) or target.startswith(
                    "//"
                ):
                    if online and target.startswith(("http://", "https://")):
                        status = check_online(target)
                        if status is not None:
                            print(f"LIEN_EN_LIGNE_CASSE {where} {status}")
                            problems += 1
                    continue
                checked += 1
                path_part, _, fragment = target.partition("#")
                path_part = urllib.parse.unquote(path_part)
                fragment = urllib.parse.unquote(fragment)
                if path_part:
                    base = (
                        "" if path_part.startswith("/") else posixpath.dirname(source)
                    )
                    rel = posixpath.normpath(
                        posixpath.join(base, path_part.lstrip("/"))
                    )
                else:
                    rel = source
                if rel == ".." or rel.startswith("../"):
                    print(f"LIEN_CASSE {where} (hors du dépôt)")
                    problems += 1
                    continue
                if private.covers(rel):
                    print(f"LIEN_PRIVE {where}")
                    problems += 1
                    continue
                if rel not in tracked and rel not in directories:
                    print(f"LIEN_CASSE {where}")
                    problems += 1
                    continue
                if fragment and rel in tracked and rel.endswith(".md"):
                    if fragment not in anchors(rel):
                        print(f"ANCRE_ABSENTE {where}")
                        problems += 1
    print(f"LIENS_VERIFIES {checked}")
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(
        prog="mesures-depot.py", description=__doc__.split("\n\n")[0]
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verifier", nargs="+", metavar="FICHIER")
    mode.add_argument("--liens", nargs="+", metavar="FICHIER")
    parser.add_argument(
        "--en-ligne",
        action="store_true",
        help="avec --liens : vérifier aussi les liens absolus (HEAD, 10 s) ; jamais en CI",
    )
    args = parser.parse_args(argv[1:])
    if args.en_ligne and not args.liens:
        parser.error("--en-ligne va avec --liens")

    root = Path(git("rev-parse", "--show-toplevel").strip())
    if args.liens:
        tracked = {p for p in git("ls-files", "-z", cwd=root).split("\0") if p}
        return check_links(args.liens, root, tracked, args.en_ligne)
    sha = git("rev-parse", "--short", "HEAD", cwd=root).strip()
    values = measure(Tree(root))
    if args.verifier:
        return verify(args.verifier, values)
    print(json.dumps({"sha": sha, "mesures": values}, indent=2, ensure_ascii=False))
    print(f"MESURES at {sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

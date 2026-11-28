"""Tests of scripts/mesures-depot.py on a throwaway git repository.

Each test builds a small repository in `tmp_path`, commits it, and runs the
script as CI runs it: a separate process, from the repository root. Nothing
reads the real repository, so a count never depends on today's tree.

Run: uv run --project api/backend pytest scripts/tests/test_mesures_depot.py -q
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "mesures-depot.py"

GIT_ENV = {
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
        cwd=repo,
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def make_repo(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    for relpath, content in files.items():
        target = root / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "fixture")
    return root


def run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


def measures(result: subprocess.CompletedProcess[str]) -> dict:
    lines = result.stdout.rstrip("\n").splitlines()
    return json.loads("\n".join(lines[:-1]))["mesures"]


CATALOG = """\
DATASET_CATALOG: dict[str, object] = {
    "ban": object(),
    "dvf": object(),
    "commune": object(),
}
"""

SCOPE = 'SCOPE_EXCLUDED_KEYS: frozenset[str] = frozenset({"commune"})\n'

REGISTRY = '''\
"""Registry.

    @register_pipeline("monuments")
    class MonumentsPipeline(BasePipeline):
        ...
"""


def register_pipeline(name):
    def decorator(cls):
        registry.register(name, cls)
        return cls

    return decorator
'''

PIPELINE_CALL = """\
class APipeline:
    pass


from app.etl.registry import registry  # noqa: E402

registry.register(APipeline)
"""

PIPELINE_DECORATOR = """\
from app.etl.registry import register_pipeline


@register_pipeline("b")
class BPipeline:
    pass
"""

OTHER_REGISTRY = """\
class ValidatorRegistry:
    def register(self, name, cls):
        pass


registry = ValidatorRegistry()


def register_validator(name):
    def decorator(cls):
        registry.register(name, cls)
        return cls

    return decorator
"""

TESTS_PY = '''\
import textwrap


def helper():
    return 1


def test_one():
    assert helper()


async def test_two():
    pass


class TestThing:
    def test_three(self):
        body = textwrap.dedent("""
def test_not_a_test():
    pass
""")
        assert body
'''

DECISIONS = """\
# Décisions

| Id | Décision |
|---|---|
| D-01 | first |
| D-01 | first, amended |

## D-02 — second

- **D-03 — third** (2026-11-27) : voir D-04, jamais définie ici.
"""

SVELTE = "<script>\n\n  let x = 1;\n</script>\n"


def full_repo(tmp_path: Path) -> Path:
    return make_repo(
        tmp_path / "repo",
        {
            "api/backend/app/common/source_catalog.py": CATALOG,
            "api/backend/app/scope/model.py": SCOPE,
            "api/backend/app/etl/registry.py": REGISTRY,
            "api/backend/app/etl_a/pipeline.py": PIPELINE_CALL,
            "api/backend/app/etl_b/pipeline.py": PIPELINE_DECORATOR,
            "api/backend/app/validation/base.py": OTHER_REGISTRY,
            "api/backend/migrations/versions/001_first.py": "x = 1\n",
            "api/backend/migrations/versions/002_second.py": "x = 2\n",
            "api/backend/migrations/versions/__init__.py": "",
            "api/backend/migrations/versions/README": "not a migration\n",
            "api/backend/tests/test_things.py": TESTS_PY,
            "api/backend/tests/conftest.py": "def test_in_conftest():\n    pass\n",
            "api/backend/tests/integration/other_test.py": "def test_four():\n    pass\n",
            "frontend/src/a.test.ts": "it('a', () => {});\n",
            "frontend/src/b.test.js": "it('b', () => {});\n",
            "frontend/scripts/c.test.mjs": "it('c', () => {});\n",
            "frontend/tests/e2e/home.spec.ts": "test('home', () => {});\n",
            "frontend/src/App.svelte": SVELTE,
            "frontend/src/lib/util.ts": "export const a = 1;\n\nexport const b = 2;\n",
            ".github/workflows/one.yml": "name: one\n",
            ".github/workflows/two.yaml": "name: two\n",
            ".github/dependabot.yml": "version: 2\n",
            "docs/DECISIONS.md": DECISIONS,
        },
    )


# --- Task 1: the measures -------------------------------------------------


def test_prints_json_then_the_sha_line(tmp_path):
    repo = full_repo(tmp_path)
    result = run(repo)
    assert result.returncode == 0, result.stderr
    sha = git(repo, "rev-parse", "--short", "HEAD").strip()
    assert result.stdout.rstrip("\n").splitlines()[-1] == f"MESURES at {sha}"
    for key, entry in measures(result).items():
        assert set(entry) == {"valeur", "methode"}, key
        assert entry["methode"].strip(), key


def test_counts_each_key(tmp_path):
    got = {
        key: entry["valeur"]
        for key, entry in measures(run(full_repo(tmp_path))).items()
    }
    assert got == {
        # Catalogue keys minus the scope exclusion, as the public page counts them.
        "sources_servies": 2,
        "migrations": 2,
        # test_one, test_two, test_three, test_in_conftest, test_four; not the
        # function written inside a string.
        "tests_python": 5,
        "fichiers_tests_python": 2,
        "fichiers_tests_site": 3,
        "fichiers_tests_navigateur": 1,
        "workflows": 2,
        "decisions": 3,
        "modules_import": 2,
        "lignes_python": got["lignes_python"],
        # util.ts (2), a.test.ts (1), home.spec.ts (1): tests are code too.
        "lignes_typescript": 4,
        "lignes_svelte": 3,
    }
    assert got["lignes_python"] > 0


def test_measures_the_tracked_tree_not_the_working_tree(tmp_path):
    repo = full_repo(tmp_path)
    (repo / "frontend/src/Untracked.svelte").write_text("<p>x</p>\n", encoding="utf-8")
    (repo / "frontend/src/App.svelte").write_text(
        SVELTE + "<p>more</p>\n", encoding="utf-8"
    )
    (repo / "api/backend/migrations/versions/003_untracked.py").write_text("x = 3\n")
    got = measures(run(repo))
    assert got["lignes_svelte"]["valeur"] == 3
    assert got["migrations"]["valeur"] == 2


def test_sources_without_catalogue_say_so(tmp_path):
    repo = make_repo(tmp_path / "bare", {"README.md": "# x\n"})
    result = run(repo)
    assert result.returncode == 0, result.stderr
    sources = measures(result)["sources_servies"]
    assert sources["valeur"] is None
    assert "introuvable" in sources["methode"]


# --- Task 2: figures tagged in Markdown -----------------------------------


def repo_with_tests(tmp_path: Path, count: int, readme: str) -> Path:
    body = "".join(f"def test_{n}():\n    pass\n" for n in range(count))
    return make_repo(
        tmp_path / "tagged",
        {"api/tests/test_many.py": body, "README.md": readme},
    )


def tag(key: str, shown: str) -> str:
    return f"<!-- mesure:{key} -->{shown}<!-- /mesure -->"


def test_right_figure_passes(tmp_path):
    repo = repo_with_tests(
        tmp_path, 10, f"# x\n\nPlus de {tag('tests_python', '10')} tests.\n"
    )
    result = run(repo, "--verifier", "README.md")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "MESURES_VERIFIEES 1" in result.stdout


def test_figure_at_ninety_percent_passes(tmp_path):
    repo = repo_with_tests(tmp_path, 10, f"{tag('tests_python', '9')}\n")
    assert run(repo, "--verifier", "README.md").returncode == 0


def test_figure_above_the_measure_fails_and_names_the_key(tmp_path):
    repo = repo_with_tests(
        tmp_path, 10, f"# x\n\nPlus de {tag('tests_python', '11')} tests.\n"
    )
    result = run(repo, "--verifier", "README.md")
    assert result.returncode == 1
    assert (
        "MESURE_FAUSSE README.md:3 tests_python affiché=11 mesuré=10" in result.stdout
    )


def test_figure_under_ninety_percent_fails(tmp_path):
    repo = repo_with_tests(tmp_path, 10, f"{tag('tests_python', '8')}\n")
    result = run(repo, "--verifier", "README.md")
    assert result.returncode == 1
    assert "MESURE_FAUSSE README.md:1 tests_python affiché=8 mesuré=10" in result.stdout


def test_unknown_key_fails(tmp_path):
    repo = repo_with_tests(tmp_path, 10, f"{tag('tests_rust', '10')}\n")
    result = run(repo, "--verifier", "README.md")
    assert result.returncode == 1
    assert "MESURE_INCONNUE README.md:1 tests_rust" in result.stdout


def test_key_without_value_fails(tmp_path):
    # No catalogue in this repository: sources_servies has no value to compare.
    repo = repo_with_tests(tmp_path, 10, f"{tag('sources_servies', '40')}\n")
    result = run(repo, "--verifier", "README.md")
    assert result.returncode == 1
    assert "MESURE_FAUSSE README.md:1 sources_servies affiché=40 mesuré=inconnu" in (
        result.stdout
    )


def test_unreadable_figure_fails(tmp_path):
    repo = repo_with_tests(tmp_path, 10, f"{tag('tests_python', 'dix')}\n")
    result = run(repo, "--verifier", "README.md")
    assert result.returncode == 1
    assert "MESURE_ILLISIBLE README.md:1 tests_python" in result.stdout


def test_figures_with_thin_or_no_break_spaces_are_read(tmp_path):
    shown = [
        tag("tests_python", "1\u00a0000"),  # no-break space
        tag("tests_python", "1\u202f000"),  # narrow no-break space
        tag("tests_python", "1 000"),
    ]
    repo = repo_with_tests(tmp_path, 1000, "\n".join(shown) + "\n")
    result = run(repo, "--verifier", "README.md")
    assert result.returncode == 0, result.stdout
    assert "MESURES_VERIFIEES 3" in result.stdout


def test_spaced_figure_above_the_measure_still_fails(tmp_path):
    repo = repo_with_tests(tmp_path, 1000, f"{tag('tests_python', '1\u202f001')}\n")
    result = run(repo, "--verifier", "README.md")
    assert result.returncode == 1
    assert "affiché=1001 mesuré=1000" in result.stdout


def test_no_tag_passes_and_says_so(tmp_path):
    repo = repo_with_tests(tmp_path, 10, "# Rien à mesurer\n")
    result = run(repo, "--verifier", "README.md", "docs/recits/*.md")
    assert result.returncode == 0, result.stdout
    assert "MESURES absent docs/recits/*.md" in result.stdout
    assert result.stdout.rstrip("\n").splitlines()[-1] == "MESURES_VERIFIEES 0"


# --- Task 3: relative links ----------------------------------------------

PUBLIC_PATHS = (SCRIPT.parent / "public-paths.sh").read_text(encoding="utf-8")

TARGET = """\
# Cible

## Décisions de phase 4.2

## D-54 — Dérogations, 2026-09-25

## Le `--verifier` et [son lien](https://example.com)

## Répété

## Répété

<a id="ancre-html"></a>
"""


def links_repo(
    tmp_path: Path, readme: str, extra: dict[str, str] | None = None
) -> Path:
    return make_repo(
        tmp_path / "links",
        {
            "scripts/public-paths.sh": PUBLIC_PATHS,
            "docs/CIBLE.md": TARGET,
            "docs/recits/un.md": "# Un\n\n[retour](../CIBLE.md#cible)\n",
            "docs/image.png": "not really a png\n",
            ".planning/STATE.md": "# private\n",
            "infra/pve02/deploy.sh": "echo private\n",
            "README.md": readme,
            **(extra or {}),
        },
    )


def test_right_links_pass(tmp_path):
    readme = "\n".join(
        [
            "# Titre du README",
            "[cible](docs/CIBLE.md) et ![image](docs/image.png 'légende')",
            "[section](docs/CIBLE.md#décisions-de-phase-42)",
            "[tiret](docs/CIBLE.md#d-54--dérogations-2026-09-25)",
            "[code](docs/CIBLE.md#le---verifier-et-son-lien)",
            "[doublon](docs/CIBLE.md#répété-1) [html](docs/CIBLE.md#ancre-html)",
            "[ici](#titre-du-readme) [dossier](docs/recits/) [racine](/docs/CIBLE.md)",
            "[web](https://example.com/absent) [courriel](mailto:x@example.invalid)",
            "[ref]: docs/CIBLE.md",
            "```",
            "[dans du code](docs/absent.md)",
            "```",
            "`[en ligne de code](docs/absent.md)`",
        ]
    )
    repo = links_repo(tmp_path, readme + "\n")
    result = run(repo, "--liens", "README.md", "docs/recits/un.md")
    assert result.returncode == 0, result.stdout
    assert result.stdout.rstrip("\n").splitlines()[-1] == "LIENS_VERIFIES 12"


def test_missing_file_fails(tmp_path):
    repo = links_repo(tmp_path, "# x\n\n[absent](docs/absent.md)\n")
    result = run(repo, "--liens", "README.md")
    assert result.returncode == 1
    assert "LIEN_CASSE README.md:3 docs/absent.md" in result.stdout


def test_untracked_file_fails(tmp_path):
    repo = links_repo(tmp_path, "[brouillon](docs/brouillon.md)\n")
    (repo / "docs/brouillon.md").write_text("# pas suivi\n", encoding="utf-8")
    result = run(repo, "--liens", "README.md")
    assert result.returncode == 1
    assert "LIEN_CASSE README.md:1 docs/brouillon.md" in result.stdout


def test_link_to_a_private_path_fails(tmp_path):
    repo = links_repo(tmp_path, "[état](.planning/STATE.md)\n")
    result = run(repo, "--liens", "README.md")
    assert result.returncode == 1
    assert "LIEN_PRIVE README.md:1 .planning/STATE.md" in result.stdout


def test_private_path_reached_through_dot_dot_fails(tmp_path):
    repo = links_repo(
        tmp_path,
        "# x\n",
        {"docs/EXPLOITATION.md": "[script](../infra/pve02/deploy.sh)\n"},
    )
    result = run(repo, "--liens", "docs/EXPLOITATION.md")
    assert result.returncode == 1
    assert "LIEN_PRIVE docs/EXPLOITATION.md:1 ../infra/pve02/deploy.sh" in result.stdout


def test_missing_anchor_fails(tmp_path):
    repo = links_repo(
        tmp_path, "[section](docs/CIBLE.md#absente)\n[ici](#nulle-part)\n"
    )
    result = run(repo, "--liens", "README.md")
    assert result.returncode == 1
    assert "ANCRE_ABSENTE README.md:1 docs/CIBLE.md#absente" in result.stdout
    assert "ANCRE_ABSENTE README.md:2 #nulle-part" in result.stdout


def test_missing_file_argument_is_reported_and_skipped(tmp_path):
    repo = links_repo(tmp_path, "[cible](docs/CIBLE.md)\n")
    result = run(repo, "--liens", "README.md", "docs/autres/*.md")
    assert result.returncode == 0, result.stdout
    assert "LIENS absent docs/autres/*.md" in result.stdout


def test_online_links_are_checked_only_on_request(tmp_path):
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self):  # noqa: N802
            self.send_response(200 if self.path == "/ok" else 404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        repo = links_repo(tmp_path, f"[ok]({base}/ok)\n[perdu]({base}/perdu)\n")
        assert run(repo, "--liens", "README.md").returncode == 0
        result = run(repo, "--liens", "README.md", "--en-ligne")
        assert result.returncode == 1
        assert f"LIEN_EN_LIGNE_CASSE README.md:2 {base}/perdu 404" in result.stdout
        assert f"{base}/ok" not in result.stdout
    finally:
        server.shutdown()

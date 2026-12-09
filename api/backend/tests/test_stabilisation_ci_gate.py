"""Regression witnesses for COR-03: source triggers and real pytest exits."""

import os
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/ci-data-contracts.yml"
MIRROR_GUARD = (
    "github.repository != 'AnythingLegalConsidered/app-datacommune-auto'"
    " || github.event_name == 'pull_request'"
)
SOURCES = (
    "api/backend/app/ban/queries.py",
    "api/backend/app/demographie/backfill.py",
    "api/backend/app/etl/hooks.py",
    "api/backend/app/common/matviews.py",
    "api/backend/app/etl/runner.py",
    "api/backend/app/etl_revenus/pipeline.py",
    "api/backend/app/validation/base.py",
    "api/backend/migrations/versions/future.py",
)


def _github_glob(pattern):
    # GitHub path patterns: `*` stays inside one segment, `**` crosses them.
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


# REPO-04, amended on 06/12/2026: the only expression a job may carry. The label
# comes from the repository variable `CI_RUNNER`, which the private working
# repository alone sets (to a runner it hosts, the account's hosted minutes being
# spent); anywhere else, the public repository first, it is the pinned image.
RUNS_ON = "${{ vars.CI_RUNNER || 'ubuntu-24.04' }}"


def is_github_hosted_ubuntu(label):
    """REPO-04: a GitHub-hosted Ubuntu image, never a self-hosted runner written
    in a workflow (once the repository is public, any fork could run code on
    one through a pull request). The image is pinned (`ubuntu-24.04`), not
    GitHub's moving default, so a label list or anything naming `self-hosted`
    is refused. `RUNS_ON` is accepted as it stands, and nothing near it: it
    resolves to the pinned image wherever `CI_RUNNER` is not set."""
    return label == RUNS_ON or (
        isinstance(label, str)
        and label.startswith("ubuntu-")
        and "self-hosted" not in label
    )


def push_triggers(push, path):
    """Whether a push changing `path` runs the workflow: `paths` patterns apply
    in order, the last one matching decides, a `!` pattern excludes."""
    assert "paths-ignore" not in push
    triggered = False
    for pattern in push["paths"]:
        if _github_glob(pattern.removeprefix("!")).match(path):
            triggered = not pattern.startswith("!")
    return triggered


@pytest.mark.parametrize("source", SOURCES)
def test_sources_trigger_their_postgis_gate(source):
    # BaseLoader preserves the YAML 1.2 key "on" used by GitHub Actions.
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    push = workflow["on"]["push"]
    # Branch strategy `none` since plan 01-07: `master` is the only branch.
    assert push["branches"] == ["master"]
    # Since quick 261024-f9r the push filter drops prose only: every source
    # still reaches the PostGIS gate on master.
    assert push_triggers(push, source)
    # REPO-04: no kept job may route back to the stopped homelab runner.
    assert all(
        is_github_hosted_ubuntu(job["runs-on"]) for job in workflow["jobs"].values()
    )
    pull_request = workflow["on"]["pull_request"]
    assert any(fnmatchcase(source, p) for p in pull_request["paths"])
    assert "postgis-integration" in workflow["jobs"]
    assert "postgis-integration" in workflow["jobs"]["required-contracts"]["needs"]


@pytest.mark.parametrize(
    ("runs_on", "accepted"),
    [
        ("ubuntu-24.04", True),
        ("${{ vars.CI_RUNNER || 'ubuntu-24.04' }}", True),
        # The variable with another fallback, or another variable, is refused.
        ("${{ vars.CI_RUNNER || 'self-hosted' }}", False),
        ("${{ vars.CI_RUNNER || 'homelab' }}", False),
        ("${{ vars.OTHER || 'ubuntu-24.04' }}", False),
        ("${{ vars.CI_RUNNER }}", False),
        ("homelab", False),
        ("self-hosted", False),
        ("[self-hosted, linux]", False),
        ("ubuntu-self-hosted", False),
        ("windows-2025", False),
    ],
)
def test_runner_rule_refuses_self_hosted_labels(runs_on, accepted):
    # Parsed like a workflow, so a label list stays a list.
    job = yaml.load(f"runs-on: {runs_on}", Loader=yaml.BaseLoader)
    assert is_github_hosted_ubuntu(job["runs-on"]) is accepted


def test_every_workflow_job_runs_on_a_pinned_hosted_ubuntu():
    # REPO-04 for all workflows, not only this gate's: the image is pinned, and
    # `CI_RUNNER` is the single way around it.
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        jobs = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        for name, job in jobs["jobs"].items():
            assert job["runs-on"] == RUNS_ON, (path.name, name)


@pytest.mark.parametrize(
    ("path", "triggered"),
    [
        ("docs/DECISIONS.md", False),
        (".planning/STATE.md", False),
        ("docs/audit-stabilisation-2026-09-08/lot-11/recovery/probe.py", True),
        # Read by tests/integration/test_route_scope_conformity.py.
        (".planning/phases/02-donnees-reparees-rejouables/02-DATASETS.md", True),
        ("README.md", True),
        (".github/workflows/ci-data-contracts.yml", True),
        ("api/backend/.dockerignore", True),
        ("scripts/run_contract_integration.ps1", True),
    ],
)
def test_push_skips_only_prose_nobody_reads(path, triggered):
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    assert push_triggers(workflow["on"]["push"], path) is triggered


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("def test_ok(): assert True", 0),
        ("def test_bad(): assert False", 1),
        ("import pytest\ndef test_skip(): pytest.skip('required DB absent')", 1),
        ("import pytest\n@pytest.mark.xfail\ndef test_xfail(): assert False", 1),
        (
            "import pytest\npytest.skip('missing dependency', allow_module_level=True)",
            1,
        ),
        (
            "import pytest\n@pytest.fixture\n"
            "def db(): pytest.skip('required DB absent during setup')\n"
            "def test_setup(db): pass",
            1,
        ),
        (
            "import pytest\ndef test_ok(): assert True\n"
            "def test_skip(): pytest.skip('one required case omitted')",
            1,
        ),
        ("# no tests", 1),
    ],
)
@pytest.mark.parametrize("terminal", [True, False])
@pytest.mark.parametrize("collect_only", [False, True])
def test_required_gate_uses_real_process_exit(
    tmp_path, body, expected, terminal, collect_only
):
    probe = tmp_path / "test_probe.py"
    probe.write_text(body, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "api/backend"))
    # Options can be inherited by the wrapper through PYTEST_ADDOPTS.
    env["PYTEST_ADDOPTS"] = " ".join(
        option
        for option in (
            "" if terminal else "-p no:terminal",
            "--collect-only" if collect_only else "",
        )
        if option
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.contract_test_gate",
            "--confcutdir",
            str(tmp_path),
            "-o",
            "addopts=",
            str(probe),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == (1 if collect_only else expected), (
        result.stdout + result.stderr
    )


ROLLBACK = "tests/integration/test_migration_100_rollback.py"
NOT_RUN = (
    "NOT_RUN test_migration_100_rollback: needs the private history, "
    "run on the private CI"
)


@pytest.mark.parametrize(
    ("repository", "public"),
    [
        ("DataCommune/datacommune", True),
        ("AnythingLegalConsidered/app-datacommune", False),
        ("someone/datacommune", False),
        ("DataCommune/datacommune-fork", False),
    ],
)
def test_rollback_test_runs_everywhere_but_the_public_repository(
    tmp_path, repository, public
):
    # The rollback test archives the previously deployed SHA, which only the
    # private history holds; the public export has one commit. It is never
    # skipped (the gate above refuses skips): the public CI does not pass it
    # to the harness and says so in one line, every other repository must.
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    steps = workflow["jobs"]["postgis-integration"]["steps"]
    step = next(s for s in steps if ROLLBACK in s.get("run", ""))
    assert step["shell"] == "pwsh"
    condition = "$env:GITHUB_REPOSITORY -eq 'DataCommune/datacommune'"
    assert step["run"].count(condition) == 1
    harness = tmp_path / "harness.ps1"
    harness.write_text(
        "param([Parameter(ValueFromRemainingArguments = $true)]"
        "[string[]]$TestPaths)\n"
        '$TestPaths | ForEach-Object { "PATH $_" }\n',
        encoding="utf-8",
    )
    script = step["run"].replace(
        "./scripts/run_contract_integration.ps1", f"& '{harness}'"
    )
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
        env=dict(os.environ, GITHUB_REPOSITORY=repository),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    passed = [line.removeprefix("PATH ") for line in lines if line.startswith("PATH ")]
    listed = set(re.findall(r"tests/integration/\S+\.py", step["run"]))
    assert (ROLLBACK in passed) is not public
    assert (NOT_RUN in lines) is public
    assert set(passed) == listed - ({ROLLBACK} if public else set())
    assert len(passed) == len(set(passed))


def test_wrapper_enforces_required_test_gate():
    wrapper = ROOT / "api/backend/scripts/run_contract_integration.ps1"
    assert "-p scripts.contract_test_gate" in wrapper.read_text()
    # The console-script entry point loads plugins before cwd is importable.
    assert "& uv run python -m pytest" in wrapper.read_text()


def test_final_job_rejects_skipped_or_failed_dependencies():
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    gate = workflow["jobs"]["required-contracts"]
    # always(), so a skipped or failed dependency still reaches the check below; the
    # only other term is the mirror guard (plan 05.1-02): no job on a mirror sync.
    assert gate["if"] == "${{ always() && (" + MIRROR_GUARD + ") }}"
    assert set(gate["needs"]) == set(workflow["jobs"]) - {"required-contracts"}
    command = gate["steps"][0]["run"]
    for name in gate["needs"]:
        assert f"needs.{name}.result" in command
    assert "exit 1" in command

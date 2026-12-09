"""Workflow guards of the mirror repository (plan 05.1-02, D-147, D-150, D-151).

The workflows of this repository are copied into the private mirror
``app-datacommune-auto`` by ``infra/auto/auto-sync.sh`` and into the public
repository by the export. Two properties are locked here, on the committed YAML,
without GitHub:

1. In the mirror, a push (the sync), a schedule or a manual dispatch runs no CI
   job: only a pull request pays Actions minutes there. In the real and the public
   repositories nothing changes.
2. ``relecture-ia.yml`` runs only in the mirror, only for a pull request from an
   ``auto/`` branch, only while the mirror variable ``DC_RELECTURE`` is ``on`` (the
   level-2 emergency stop), never from ``pull_request_target`` or a comment; the job
   that runs the AI reads only, and its prompt and publisher come from the base
   commit, never from the pull request.

The ``if:`` conditions are *evaluated* by a small interpreter of the GitHub
expression subset they use, so the test proves what runs, not that a string is
present.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
MIRROR = "AnythingLegalConsidered/app-datacommune-auto"
REAL = "AnythingLegalConsidered/app-datacommune"
PUBLIC = "DataCommune/datacommune"
REVIEW = WORKFLOWS / "relecture-ia.yml"
BASE_SHA = "${{ github.event.pull_request.base.sha }}"
# Restricted to one repository by their own guard, so the mirror never runs them.
OWN_GUARD = {"dco.yml": PUBLIC, "relecture-ia.yml": MIRROR}
CI_WORKFLOWS = {
    "ci-api.yml",
    "ci-frontend.yml",
    "ci-data-contracts.yml",
    "docs-garde.yml",
    "secret-scan.yml",
    "security-audit.yml",
}


# --- a small evaluator of GitHub expressions ---------------------------------------
# Subset: string literals, true/false, dotted context paths, ! == != && || ( ), and
# always(), success(), startsWith(). String comparisons ignore case, as GitHub's do.
_TOKEN = re.compile(
    r"\s*(?:('(?:[^']|'')*')|(&&|\|\||==|!=|!|\(|\)|,)|([A-Za-z_][A-Za-z0-9_.\-]*))"
)


class Expression:
    def __init__(self, text: str, context: dict[str, str]) -> None:
        text = text.strip()
        if text.startswith("${{") and text.endswith("}}"):
            text = text[3:-2]
        self.tokens = self._tokenize(text.strip())
        self.pos = 0
        self.context = context

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        out, pos = [], 0
        while pos < len(text):
            m = _TOKEN.match(text, pos)
            if not m or m.end() == pos:
                raise ValueError(f"unsupported expression at {text[pos:]!r}")
            out.append(next(g for g in m.groups() if g is not None))
            pos = m.end()
        return out

    def value(self) -> bool:
        result = self._disjunction()
        assert self.pos == len(self.tokens), f"trailing tokens in {self.tokens}"
        return bool(result)

    def _peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _take(self) -> str:
        self.pos += 1
        return self.tokens[self.pos - 1]

    def _call(self, name: str):
        args = []
        while self._peek() != ")":
            args.append(self._disjunction())
            if self._peek() == ",":
                self._take()
        self._take()
        functions = {
            "always": lambda: True,
            "success": lambda: True,  # the jobs it guards: their needs succeeded
            "startswith": lambda a, b: str(a).lower().startswith(str(b).lower()),
        }
        return functions[name.lower()](*args)

    def _primary(self):
        tok = self._take()
        if tok == "(":
            inner = self._disjunction()
            assert self._take() == ")"
            return inner
        if tok == "!":
            return not self._primary()
        if tok.startswith("'"):
            return tok[1:-1].replace("''", "'")
        if tok in ("true", "false"):
            return tok == "true"
        if self._peek() == "(":
            self._take()
            return self._call(tok)
        return self.context.get(tok, "")  # an unset variable reads as ""

    def _comparison(self):
        left = self._primary()
        while self._peek() in ("==", "!="):
            op = self._take()
            same = str(left).lower() == str(self._primary()).lower()
            left = same if op == "==" else not same
        return left

    def _conjunction(self):
        result = self._comparison()
        while self._peek() == "&&":
            self._take()
            right = self._comparison()
            result = bool(result) and bool(right)
        return result

    def _disjunction(self):
        result = self._conjunction()
        while self._peek() == "||":
            self._take()
            right = self._conjunction()
            result = bool(result) or bool(right)
        return result


def evaluate(text: str, context: dict[str, str]) -> bool:
    return Expression(text, context).value()


def runs(job: dict, context: dict[str, str]) -> bool:
    """Whether a job starts, its `needs` having succeeded."""
    condition = job.get("if")
    return True if condition is None else evaluate(str(condition), context)


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    # PyYAML (YAML 1.1) reads the bare key ``on`` as the boolean ``True``.
    on = workflow["on"] if "on" in workflow else workflow[True]
    if isinstance(on, dict):
        return on
    return {name: None for name in ([on] if isinstance(on, str) else on)}


def _ctx(repo: str, event: str, head: str = "", relecture: str | None = None) -> dict:
    ctx = {
        "github.repository": repo,
        "github.event_name": event,
        "github.head_ref": head,
    }
    if relecture is not None:
        ctx["vars.DC_RELECTURE"] = relecture
    return ctx


def _ci_workflows() -> list[Path]:
    return sorted(p for p in WORKFLOWS.glob("*.yml") if p.name not in OWN_GUARD)


def test_evaluator_reads_the_subset() -> None:
    assert evaluate("${{ always() }}", {})
    assert evaluate("a == 'X' || b != 'y'", {"a": "x", "b": "y"})
    assert not evaluate("!(a == 'x') && always()", {"a": "x"})
    assert evaluate("startsWith(h, 'auto/')", {"h": "auto/12-fix"})
    assert not evaluate("vars.DC_RELECTURE == 'on'", {})


@pytest.mark.parametrize("path", _ci_workflows(), ids=lambda p: p.name)
def test_mirror_runs_no_ci_job_outside_pull_requests(path: Path) -> None:
    workflow = _load(path)
    triggers = _triggers(workflow)
    for name, job in workflow["jobs"].items():
        for event in (e for e in triggers if e != "pull_request"):
            assert not runs(job, _ctx(MIRROR, event)), (
                f"{path.name}:{name} runs on {event} in the mirror"
            )
        if "pull_request" in triggers:
            assert runs(job, _ctx(MIRROR, "pull_request")), (
                f"{path.name}:{name} skips pull requests in the mirror"
            )


@pytest.mark.parametrize("path", _ci_workflows(), ids=lambda p: p.name)
def test_real_and_public_repositories_unchanged(path: Path) -> None:
    workflow = _load(path)
    for name, job in workflow["jobs"].items():
        for repo in (REAL, PUBLIC):
            for event in _triggers(workflow):
                assert runs(job, _ctx(repo, event)), (
                    f"{path.name}:{name} no longer runs on {event} in {repo}"
                )


def test_every_workflow_is_covered() -> None:
    assert set(OWN_GUARD) <= {p.name for p in WORKFLOWS.glob("*.yml")}
    assert {p.name for p in _ci_workflows()} >= CI_WORKFLOWS


# --- relecture-ia.yml -----------------------------------------------------------------


def _review() -> dict:
    return _load(REVIEW)


def _steps(job: str) -> list[dict]:
    return _review()["jobs"][job]["steps"]


def _uses(steps: list[dict], prefix: str) -> list[dict]:
    return [s for s in steps if s.get("uses", "").startswith(prefix)]


def test_review_triggers_only_on_pull_request() -> None:
    triggers = _triggers(_review())
    # Never pull_request_target, issue_comment, push: a comment relaunches nothing.
    assert set(triggers) == {"pull_request"}
    types = set(triggers["pull_request"]["types"])
    assert types == {"opened", "synchronize", "reopened"}


@pytest.mark.parametrize(
    ("repo", "head", "relecture", "expected"),
    [
        (MIRROR, "auto/12-fix", "on", True),
        (MIRROR, "auto/12-fix", "ON", True),  # GitHub compares without case
        (MIRROR, "auto/12-fix", "off", False),  # level-2 emergency stop
        (MIRROR, "auto/12-fix", "", False),
        (MIRROR, "auto/12-fix", None, False),  # variable absent
        (MIRROR, "feat/12-fix", "on", False),  # not an AI branch
        (REAL, "auto/12-fix", "on", False),
        (PUBLIC, "auto/12-fix", "on", False),
    ],
)
def test_review_runs_only_in_the_mirror_on_auto_branches_while_on(
    repo, head, relecture, expected
) -> None:
    for name, job in _review()["jobs"].items():
        context = _ctx(repo, "pull_request", head, relecture)
        assert runs(job, context) is expected, name


def test_review_permissions_are_exactly_declared() -> None:
    workflow = _review()
    assert workflow["permissions"] == {}
    jobs = workflow["jobs"]
    assert set(jobs) == {"relire", "publier"}
    assert jobs["relire"]["permissions"] == {"contents": "read"}
    assert jobs["publier"]["permissions"] == {
        "contents": "read",
        "pull-requests": "write",
    }
    assert jobs["publier"]["needs"] in ("relire", ["relire"])
    for job in jobs.values():
        assert job["runs-on"] == "${{ vars.CI_RUNNER || 'ubuntu-24.04' }}"
        assert 0 < job["timeout-minutes"] <= 15


def test_review_concurrency_is_one_per_pull_request() -> None:
    concurrency = _review()["concurrency"]
    assert concurrency["group"] == "relecture-${{ github.event.pull_request.number }}"
    assert concurrency["cancel-in-progress"] is True


def test_every_action_is_pinned_by_commit_sha() -> None:
    for job in ("relire", "publier"):
        for step in _steps(job):
            if "uses" in step:
                pinned = re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", step["uses"])
                assert pinned, step["uses"]


def test_codex_runs_read_only_with_trusted_instructions() -> None:
    steps = _steps("relire")
    codex = _uses(steps, "openai/codex-action@")
    assert len(codex) == 1
    inputs = codex[0]["with"]
    assert inputs["openai-api-key"] == "${{ secrets.OPENAI_API_KEY }}"
    assert inputs["safety-strategy"] == "drop-sudo"
    assert inputs["permission-profile"] == ":read-only"
    assert "sandbox" not in inputs  # mutually exclusive with permission-profile
    # The AGENTS.md of the pull request is not loaded as instructions.
    assert "project_doc_max_bytes=0" in inputs["codex-args"]
    # The prompt is built outside the checked-out pull request, from the base commit.
    assert inputs["prompt-file"].startswith("${{ runner.temp }}/")
    checkouts = _uses(steps, "actions/checkout@")
    for checkout in checkouts:
        # No token left in .git/config for the AI to read.
        assert checkout["with"]["persist-credentials"] is False
    base = [c for c in checkouts if c["with"].get("ref") == BASE_SHA]
    assert len(base) == 1 and base[0]["with"]["path"] == "base"
    assert "base/.github/relecture/prompt.md" in "\n".join(
        s.get("run", "") for s in steps
    )
    # Pull-request text reaches the prompt only through files and env, never by
    # `${{ }}` inside a script.
    for step in steps:
        assert "github.event.pull_request.title" not in step.get("run", "")
        assert "github.event.pull_request.body" not in step.get("run", "")


def test_secret_is_given_only_to_codex() -> None:
    for job in ("relire", "publier"):
        for step in _steps(job):
            text = yaml.safe_dump(step)
            if "secrets." in text:
                assert step.get("uses", "").startswith("openai/codex-action@")
                assert text.count("secrets.") == 1
                assert "secrets.OPENAI_API_KEY" in text


def test_publisher_comes_from_the_base_commit() -> None:
    steps = _steps("publier")
    checkouts = _uses(steps, "actions/checkout@")
    assert len(checkouts) == 1
    assert checkouts[0]["with"]["ref"] == BASE_SHA
    assert checkouts[0]["with"]["persist-credentials"] is False
    assert "bash base/.github/relecture/publier-avis.sh" in "\n".join(
        s.get("run", "") for s in steps
    )
    assert "github.event.pull_request.head.sha" in yaml.safe_dump(steps)

"""The CI and release workflows match contracts/release-workflow.md (feature 009)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"
Json = dict[str, Any]


def load(name: str) -> Json:
    raw = cast("dict[Any, Any]", yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8")))
    # YAML 1.1 reads the key ``on`` as True.
    raw["on"] = raw.pop(True)
    return cast("Json", raw)


def steps(job: Json) -> list[Json]:
    return cast("list[Json]", job.get("steps", []))


def runs(job: Json) -> str:
    return "\n".join(str(s.get("run", "")) for s in steps(job))


@pytest.fixture(scope="module")
def ci() -> Json:
    return load("ci.yml")


def test_ci_is_callable_and_not_triggered_by_tags(ci: Json) -> None:
    triggers = ci["on"]
    assert "workflow_call" in triggers
    assert triggers["push"] == {"branches": ["**"]}
    assert "github.event_name" in ci["concurrency"]["group"]
    assert "github.workflow" in ci["concurrency"]["group"]


def test_ci_checks_the_examples_bundle(ci: Json) -> None:
    job = ci["jobs"]["examples-bundle"]
    script = runs(job)
    assert "uv build" in script
    assert "tools/examples_bundle.py check --wheel dist/*.whl" in script
    assert "permissions" not in job


def test_ci_jobs_use_the_lock(ci: Json) -> None:
    for name, job in ci["jobs"].items():
        assert "uv sync --locked" in runs(job), name


@pytest.fixture(scope="module")
def release() -> Json:
    return load("release.yml")


def jobs(release: Json) -> dict[str, Json]:
    return cast("dict[str, Json]", release["jobs"])


def needs(job: Json) -> set[str]:
    value = job.get("needs", [])
    return {value} if isinstance(value, str) else set(value)


def uses(job: Json) -> list[str]:
    return [str(s["uses"]) for s in steps(job) if "uses" in s]


def test_release_triggers_and_permissions(release: Json) -> None:
    triggers = release["on"]
    assert triggers["push"] == {"tags": ["v[0-9]+.[0-9]+.[0-9]+"]}
    assert triggers["workflow_dispatch"]["inputs"]["tag"]["required"] is True
    assert release["permissions"] == {"contents": "read"}
    assert "inputs.tag" in release["concurrency"]["group"]
    assert "github.ref_name" in release["concurrency"]["group"]
    assert release["concurrency"]["cancel-in-progress"] is False


def test_release_job_order(release: Json) -> None:
    j = jobs(release)
    assert list(j) == [
        "verify",
        "gates",
        "build",
        "testpypi",
        "pypi",
        "examples",
        "examples-verify",
        "github-release",
    ]
    assert needs(j["verify"]) == set()
    assert needs(j["gates"]) == {"verify"}
    assert needs(j["build"]) == {"verify", "gates"}
    assert "build" in needs(j["testpypi"])
    assert needs(j["pypi"]) == {"testpypi"}
    assert needs(j["examples"]) == {"verify", "pypi"}
    assert "examples" in needs(j["examples-verify"])
    assert "examples-verify" in needs(j["github-release"])
    assert j["gates"]["uses"] == "./.github/workflows/ci.yml"


def test_jobs_need_every_job_whose_outputs_they_read(release: Json) -> None:
    """``needs.<job>`` is only available for jobs listed in ``needs`` (empty otherwise)."""
    import re  # noqa: PLC0415

    for name, job in jobs(release).items():
        text = yaml.safe_dump(job)
        used = set(re.findall(r"needs\.([A-Za-z0-9_-]+)\.", text))
        assert used <= needs(job), (name, used - needs(job))


def test_only_the_publish_jobs_get_an_identity_token(release: Json) -> None:
    j = jobs(release)
    for name in ("testpypi", "pypi"):
        assert j[name]["permissions"] == {"id-token": "write", "contents": "read"}, name
    assert j["testpypi"]["environment"]["name"] == "testpypi"
    assert j["pypi"]["environment"]["name"] == "pypi"
    for name, job in j.items():
        if name not in {"testpypi", "pypi"}:
            assert "id-token" not in job.get("permissions", {}), name
    assert j["github-release"]["permissions"] == {"contents": "write"}


def test_publish_steps(release: Json) -> None:
    j = jobs(release)

    def publish(job: Json) -> Json:
        return next(
            s
            for s in steps(job)
            if str(s.get("uses", "")).startswith("pypa/gh-action-pypi-publish")
        )

    testpypi, pypi = publish(j["testpypi"]), publish(j["pypi"])
    assert testpypi["with"] == {
        "repository-url": "https://test.pypi.org/legacy/",
        "skip-existing": True,
    }
    assert "with" not in pypi
    smoke = runs(j["testpypi"])
    assert "explicit = true" in smoke
    assert 'fhir-resource-access-control-manager = { index = "testpypi" }' in smoke
    assert "wait-index https://test.pypi.org/simple/" in smoke


def test_reruns_never_upload(release: Json) -> None:
    j = jobs(release)
    for name in ("gates", "build", "testpypi", "pypi"):
        assert j[name]["if"] == "github.event_name == 'push'", name
    for name in ("examples", "examples-verify", "github-release"):
        condition = j[name]["if"]
        assert "!cancelled()" in condition, name
        assert "!failure()" in condition, name
    assert "github.event_name == 'workflow_dispatch'" in j["examples"]["if"]
    assert "needs.examples.result == 'success'" in j["examples-verify"]["if"]
    assert "needs.examples-verify.result == 'success'" in j["github-release"]["if"]


def test_checkouts_have_full_history_and_no_secrets(release: Json) -> None:
    text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
    assert "secrets." not in text
    for name, job in jobs(release).items():
        for step in steps(job):
            if str(step.get("uses", "")).startswith("actions/checkout"):
                assert step["with"]["fetch-depth"] == 0, name


def test_verify_checks(release: Json) -> None:
    script = runs(jobs(release)["verify"])
    for command in (
        "release_checks.py tag-version",
        "git merge-base --is-ancestor",
        "release_notes.py",
        "release_checks.py pypi-absent",
        "release_checks.py pypi-present",
    ):
        assert command in script, command


def test_build_checks_the_version(release: Json) -> None:
    script = runs(jobs(release)["build"])
    assert "uv build" in script
    assert "release_checks.py dist-version dist" in script
    assert "fracm.__version__" in script


def test_examples_jobs(release: Json) -> None:
    j = jobs(release)
    script = runs(j["examples"])
    assert "wait-index https://pypi.org/simple/" in script
    assert "examples_bundle.py build --version" in script
    verify = j["examples-verify"]
    assert verify["strategy"]["matrix"]["python-version"] == ["3.11", "3.12", "3.13", "3.14"]
    assert not any(u.startswith("actions/checkout") for u in uses(verify))
    checks = runs(verify)
    assert "uv sync --locked --python" in checks
    assert "uvicorn brands_server:app" in checks


def test_github_release(release: Json) -> None:
    job = jobs(release)["github-release"]
    script = runs(job)
    assert "release_notes.py" in script
    assert "--sums SHA256SUMS" in script
    assert "release_checks.py download-dist" in script
    assert 'gh release create "$TAG" --verify-tag' in script
    assert 'gh release upload "$TAG" "${files[@]}" --clobber' in script
    assert "gh release edit" in script

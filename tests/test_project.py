"""Tests for whether a repository requires the host a local stub calls."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from examplehost.cli import HOST as EXAMPLE
from typer.testing import CliRunner

from pkgskills import project
from pkgskills.cli import typer_app
from pkgskills.host import Host
from pkgskills.testing import Sandbox

runner = CliRunner()

DIST = EXAMPLE.dist


def _lock(root: Path, *names: str) -> None:
    packages = "".join(
        f'[[package]]\nname = "{name}"\nversion = "1.0"\n\n' for name in names
    )
    (root / "uv.lock").write_text("version = 1\n\n" + packages, encoding="utf-8")


def _project(root: Path, text: str) -> None:
    (root / "pyproject.toml").write_text(text, encoding="utf-8")


# -- names -------------------------------------------------------------------


def test_names_compare_normalized() -> None:
    assert project.normalize("My_Pkg.Name--x") == "my-pkg-name-x"


def test_a_project_file_lists_every_place_a_requirement_can_sit() -> None:
    names = project.declared_names(
        {
            "project": {
                "name": "Own.Name",
                "dependencies": ["alpha>=1", "Beta_Two[extra] ; python_version>'3'"],
                "optional-dependencies": {"docs": ["gamma==2"]},
            },
            "dependency-groups": {
                "dev": ["delta", {"include-group": "test"}],
                "test": ["epsilon @ https://example.com/e.whl"],
            },
            "tool": {"uv": {"dev-dependencies": ["zeta~=1.0"]}},
        }
    )
    assert names == {
        "own-name",
        "alpha",
        "beta-two",
        "gamma",
        "delta",
        "epsilon",
        "zeta",
    }


def test_a_project_file_of_the_wrong_shape_lists_nothing() -> None:
    assert project.declared_names({}) == set()
    assert project.declared_names({"project": "x", "tool": {"uv": []}}) == set()
    assert project.declared_names({"project": {"dependencies": "alpha"}}) == set()
    # A requirement that does not begin with a name is skipped.
    assert project.declared_names({"project": {"dependencies": ["", "-e ."]}}) == set()


def test_a_lock_lists_its_packages() -> None:
    lock = {"package": [{"name": "Alpha_One"}, {"version": "1"}, "junk"]}
    assert project.locked_names(lock) == {"alpha-one"}
    assert project.locked_names({"package": "junk"}) == set()


# -- the verdict -------------------------------------------------------------


def test_a_repository_with_neither_file_does_not_require_the_host(
    box: Sandbox,
) -> None:
    reason = project.unrequired_reason(EXAMPLE, box.repo)
    assert reason == "there is no uv.lock or pyproject.toml that can be read"


def test_the_lock_decides_when_there_is_one(box: Sandbox) -> None:
    # The project file names the host, and the lock is still what is read.
    _project(box.repo, f'[project]\nname = "app"\ndependencies = ["{DIST}"]\n')
    _lock(box.repo, "app", "other")
    assert project.unrequired_reason(EXAMPLE, box.repo) == "uv.lock does not list it"
    # A host that arrives through another dependency is in the lock only.
    _project(box.repo, '[project]\nname = "app"\ndependencies = ["other"]\n')
    _lock(box.repo, "app", "other", DIST.upper().replace("-", "_"))
    assert project.unrequired_reason(EXAMPLE, box.repo) is None


def test_the_project_file_decides_without_a_lock(box: Sandbox) -> None:
    _project(box.repo, '[project]\nname = "app"\ndependencies = ["other"]\n')
    assert (
        project.unrequired_reason(EXAMPLE, box.repo)
        == "pyproject.toml does not list it"
    )
    _project(box.repo, f'[dependency-groups]\ndev = ["{DIST}>=1"]\n')
    assert project.unrequired_reason(EXAMPLE, box.repo) is None


def test_a_host_requires_itself_in_its_own_repository(box: Sandbox) -> None:
    _project(box.repo, f'[project]\nname = "{DIST}"\n')
    assert project.unrequired_reason(EXAMPLE, box.repo) is None


def test_a_name_in_a_comment_or_a_longer_name_is_not_a_requirement(
    box: Sandbox,
) -> None:
    _project(
        box.repo,
        f'# {DIST}\n[project]\nname = "app"\ndependencies = ["{DIST}-extras"]\n',
    )
    assert project.unrequired_reason(EXAMPLE, box.repo) is not None


def test_a_lock_that_does_not_parse_falls_back_to_the_project_file(
    box: Sandbox,
) -> None:
    (box.repo / "uv.lock").write_text("not [ toml", encoding="utf-8")
    _project(box.repo, f'[project]\nname = "app"\ndependencies = ["{DIST}"]\n')
    assert project.unrequired_reason(EXAMPLE, box.repo) is None
    (box.repo / "pyproject.toml").write_bytes(b"\xff\xfe")
    assert "can be read" in (project.unrequired_reason(EXAMPLE, box.repo) or "")


def test_a_host_with_its_own_prefix_is_not_judged(box: Sandbox) -> None:
    host = dataclasses.replace(EXAMPLE, local_prefix="uvx --from examplehost")
    assert project.unrequired_reason(host, box.repo) is None


# -- what the commands say ---------------------------------------------------


def _run(host: Host, *args: str) -> tuple[int, str]:
    result = runner.invoke(typer_app(host), list(args))
    return result.exit_code, result.stderr


def test_a_local_install_warns_where_the_host_is_not_required(box: Sandbox) -> None:
    code, err = _run(EXAMPLE, "install", "--local")
    assert code == 0
    assert f"warning: this repository does not require {DIST}" in err
    assert f"`uv run {EXAMPLE.cli}` fails in a clone" in err


def test_a_local_install_is_quiet_where_the_host_is_required(box: Sandbox) -> None:
    _lock(box.repo, DIST)
    code, err = _run(EXAMPLE, "install", "--local")
    assert code == 0
    assert "does not require" not in err


def test_a_global_install_does_not_ask(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", lambda _: "/bin/x")
    code, err = _run(EXAMPLE, "install", "--global")
    assert code == 0
    assert "does not require" not in err


def test_a_check_notes_it_without_failing(box: Sandbox) -> None:
    _run(EXAMPLE, "install", "--local")
    code, err = _run(EXAMPLE, "install", "--local", "--check")
    assert code == 0
    assert f"note: this repository does not require {DIST}" in err
    _lock(box.repo, DIST)
    code, err = _run(EXAMPLE, "install", "--local", "--check")
    assert code == 0
    assert "does not require" not in err


def test_a_check_with_no_local_copy_does_not_ask(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, err = _run(EXAMPLE, "install", "--local", "--check")
    assert code == 1
    assert "does not require" not in err
    monkeypatch.setattr("shutil.which", lambda _: "/bin/x")
    _run(EXAMPLE, "install", "--global")
    code, err = _run(EXAMPLE, "install", "--check")
    assert code == 0
    assert "does not require" not in err

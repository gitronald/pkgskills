"""Tests for the uninstall, which removes what the host generated and no more."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from examplehost.cli import HOST as EXAMPLE
from multihost.cli import HOST as MULTI
from typer.testing import CliRunner, Result

from pkgskills import artifacts as inst
from pkgskills.cli import typer_app
from pkgskills.harness import CLAUDE_CODE, Kind
from pkgskills.host import Host, Line, Skill
from pkgskills.testing import Sandbox

runner = CliRunner()

#: Two single-source skills, installable in either mode.
TWO = dataclasses.replace(MULTI, modes=("global", "local"))

ATTR = Line(path=".gitattributes", key="docs/index.md", value="merge=union")


def _sharing() -> Host:
    """Two skills that need the same rule, one of which also needs the agent."""
    skill, rule, agent = EXAMPLE.artifacts
    assert isinstance(skill, Skill)
    first = Skill(
        name="add",
        sources=("skills/add/SKILL.md",),
        render_cli=True,
        needs=(rule.name, agent.name),
    )
    second = Skill(
        name="close",
        sources=("skills/close/SKILL.md",),
        render_cli=True,
        needs=(rule.name,),
    )
    return dataclasses.replace(EXAMPLE, artifacts=(first, second, rule, agent))


def _path(base: Path, kind: Kind, name: str) -> Path:
    return base / CLAUDE_CODE.relative_path(kind, name)


def _run(host: Host, *args: str) -> Result:
    return runner.invoke(typer_app(host), list(args))


@pytest.fixture(autouse=True)
def _on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """A global install warns when the CLI is not on ``PATH``; these do not care."""
    monkeypatch.setattr("shutil.which", lambda _: "/bin/x")


# -- from a full install to one carried skill --------------------------------


def test_a_full_local_install_is_reduced_to_one_carried_skill(box: Sandbox) -> None:
    _run(TWO, "install", "--local")
    tidy = _path(box.repo, Kind.SKILL, "tidy")
    audit = _path(box.repo, Kind.SKILL, "audit")
    assert not inst.is_carried(tidy, TWO)

    # The named check is what says the other skill is still there.
    result = _run(TWO, "install", "--local", "--check", "tidy")
    assert result.exit_code == 0
    assert "1 other skill (audit) installed here by a full install" in result.stderr
    assert "`uv run multihost uninstall audit --local`" in result.stderr

    result = _run(TWO, "uninstall", "--local", "audit", "--yes")
    assert result.exit_code == 0
    assert "removed .claude/skills/audit/SKILL.md" in result.stdout
    assert "marked .claude/skills/tidy/SKILL.md as carried" in result.stdout
    assert not audit.parent.exists()
    assert inst.is_carried(tidy, TWO)

    result = _run(TWO, "install", "--local", "--check", "tidy")
    assert result.exit_code == 0
    assert "other skill" not in result.stderr
    # A global install afterwards leaves the carried stub where it is.
    _run(TWO, "install", "--global")
    assert tidy.is_file()


def test_nothing_is_removed_without_yes(box: Sandbox) -> None:
    _run(TWO, "install", "--local")
    before = _path(box.repo, Kind.SKILL, "tidy").read_text()
    result = _run(TWO, "uninstall", "--local", "audit")
    assert result.exit_code == 1
    assert "would remove .claude/skills/audit/SKILL.md" in result.stdout
    assert "would mark .claude/skills/tidy/SKILL.md as carried" in result.stdout
    assert "re-run with --yes" in result.stderr
    assert _path(box.repo, Kind.SKILL, "audit").is_file()
    assert _path(box.repo, Kind.SKILL, "tidy").read_text() == before


def test_the_short_flag_confirms(box: Sandbox) -> None:
    _run(TWO, "install", "--local")
    assert _run(TWO, "uninstall", "--local", "-y").exit_code == 0
    assert not (box.repo / ".claude/skills").exists() or not any(
        (box.repo / ".claude/skills").iterdir()
    )


def test_with_nothing_installed_there_is_nothing_to_confirm(box: Sandbox) -> None:
    result = _run(TWO, "uninstall", "--local")
    assert result.exit_code == 0
    assert "nothing of multihost's to remove (local)" in result.stdout


def test_a_second_run_changes_nothing(box: Sandbox) -> None:
    _run(TWO, "install", "--local")
    _run(TWO, "uninstall", "--local", "audit", "-y")
    result = _run(TWO, "uninstall", "--local", "audit", "-y")
    assert result.exit_code == 0
    assert "nothing of multihost's to remove" in result.stdout


def test_a_repository_that_lost_a_stub_by_hand_is_marked_carried(
    box: Sandbox,
) -> None:
    _run(TWO, "install", "--local")
    _path(box.repo, Kind.SKILL, "audit").unlink()
    result = _run(TWO, "uninstall", "--local", "audit", "-y")
    assert "marked .claude/skills/tidy/SKILL.md as carried" in result.stdout
    assert inst.is_carried(_path(box.repo, Kind.SKILL, "tidy"), TWO)


# -- what is not the host's --------------------------------------------------


def test_a_hand_written_file_at_a_skills_path_survives(box: Sandbox) -> None:
    _run(TWO, "install", "--local")
    audit = _path(box.repo, Kind.SKILL, "audit")
    audit.write_text("mine\n", encoding="utf-8")
    result = _run(TWO, "uninstall", "--local", "-y")
    assert result.exit_code == 0
    assert "removed .claude/skills/tidy/SKILL.md" in result.stdout
    assert "left .claude/skills/audit/SKILL.md: no stamp" in result.stderr
    assert audit.read_text(encoding="utf-8") == "mine\n"


def test_a_skill_directory_that_holds_something_else_stays(box: Sandbox) -> None:
    _run(TWO, "install", "--local")
    audit = _path(box.repo, Kind.SKILL, "audit")
    (audit.parent / "notes.md").write_text("mine\n", encoding="utf-8")
    _run(TWO, "uninstall", "--local", "audit", "-y")
    assert not audit.exists()
    assert (audit.parent / "notes.md").is_file()


def test_a_symlink_or_directory_at_the_path_is_left(box: Sandbox) -> None:
    tidy = _path(box.repo, Kind.SKILL, "tidy")
    audit = _path(box.repo, Kind.SKILL, "audit")
    tidy.mkdir(parents=True)
    audit.parent.mkdir(parents=True)
    audit.symlink_to(box.home / "nowhere")
    result = _run(TWO, "uninstall", "--local", "-y")
    assert result.exit_code == 0
    assert "a directory, not a file" in result.stderr
    assert "a symlink, not a plain file" in result.stderr
    assert tidy.is_dir()
    assert audit.is_symlink()


def test_a_local_path_that_reaches_the_global_file_is_left(box: Sandbox) -> None:
    _run(TWO, "install", "--global")
    (box.repo / ".claude").symlink_to(box.home / ".claude")
    result = _run(TWO, "uninstall", "--local", "-y")
    assert "reached through a link" in result.stderr
    assert "removed .claude" not in result.stdout
    assert _path(box.home, Kind.SKILL, "tidy").is_file()


def test_a_path_that_reaches_a_skill_that_stays_is_left(box: Sandbox) -> None:
    _run(TWO, "install", "--local", "tidy")
    skills = box.repo / ".claude/skills"
    (skills / "audit").symlink_to(skills / "tidy")
    report = inst.uninstall(TWO, box.repo, "local", names=["audit"])
    assert not report.removed
    kept = (skills / "tidy/SKILL.md").relative_to(box.repo)
    assert report.left == (
        (
            skills / "audit/SKILL.md",
            f"the same file as {kept}, reached through a link or a name that "
            "differs only by case",
        ),
    )
    assert (skills / "tidy/SKILL.md").is_file()


# -- needs -------------------------------------------------------------------


def test_a_rule_another_installed_skill_needs_is_kept(box: Sandbox) -> None:
    host = _sharing()
    _run(host, "install", "--local")
    rule = _path(box.repo, Kind.RULE, "examplehost")
    agent = _path(box.repo, Kind.AGENT, "example-reviewer")

    result = _run(host, "uninstall", "--local", "add", "-y")
    assert result.exit_code == 0
    assert "removed .claude/skills/add/SKILL.md" in result.stdout
    # Only the removed skill needed the agent, and both need the rule.
    assert "removed .claude/agents/example-reviewer.md" in result.stdout
    assert "kept .claude/rules/examplehost.md" in result.stderr
    assert not agent.exists()
    assert inst.is_carried(rule, host)
    assert inst.is_carried(_path(box.repo, Kind.SKILL, "close"), host)

    # With the last skill that needs it gone, the rule goes too.
    result = _run(host, "uninstall", "--local", "close", "-y")
    assert "removed .claude/rules/examplehost.md" in result.stdout
    assert not rule.exists()


def test_a_rule_no_named_skill_needs_is_not_touched(box: Sandbox) -> None:
    # The example host's skill declares no needs.
    _run(EXAMPLE, "install", "--local")
    result = _run(EXAMPLE, "uninstall", "--local", "example", "-y")
    assert result.exit_code == 0
    rule = _path(box.repo, Kind.RULE, "examplehost")
    assert rule.is_file()
    assert not inst.is_carried(rule, EXAMPLE)


# -- the location ------------------------------------------------------------


def test_a_global_uninstall_leaves_the_repository_alone(box: Sandbox) -> None:
    _run(TWO, "install", "--global")
    _run(TWO, "install", "--local", "tidy")
    local = _path(box.repo, Kind.SKILL, "tidy")

    result = _run(TWO, "uninstall", "--global")
    assert result.exit_code == 1
    assert _path(box.home, Kind.SKILL, "tidy").is_file()

    # The host's default mode, so no flag is the same location.
    result = _run(TWO, "uninstall", "-y")
    assert result.exit_code == 0
    assert not _path(box.home, Kind.SKILL, "tidy").exists()
    assert not _path(box.home, Kind.SKILL, "audit").exists()
    assert local.is_file()


def test_a_named_global_uninstall_marks_nothing(box: Sandbox) -> None:
    _run(TWO, "install", "--global")
    result = _run(TWO, "uninstall", "--global", "audit", "-y")
    assert "as carried" not in result.stdout
    assert not inst.is_carried(_path(box.home, Kind.SKILL, "tidy"), TWO)


def test_a_mode_the_host_lacks_and_an_unknown_name_are_refused(box: Sandbox) -> None:
    result = _run(MULTI, "uninstall", "--global", "-y")
    assert result.exit_code == 1
    assert "drop --global" in result.stderr
    result = _run(TWO, "uninstall", "--local", "nope", "-y")
    assert result.exit_code == 1
    assert "no skill named 'nope'" in result.stderr


def test_a_local_uninstall_in_the_home_directory_is_refused(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch, no_outer_markers: None
) -> None:
    monkeypatch.chdir(box.home)
    result = _run(TWO, "uninstall", "--local", "-y")
    assert result.exit_code == 1
    assert "is the home directory" in result.stderr


# -- the rest of what an install did -----------------------------------------


def test_a_previous_name_goes_with_the_artifact(box: Sandbox) -> None:
    _run(EXAMPLE, "install", "--local")
    skill = dataclasses.replace(
        EXAMPLE.skills[0], name="fresh", previous_names=("example", "older")
    )
    renamed = dataclasses.replace(EXAMPLE, artifacts=(skill, *EXAMPLE.artifacts[1:]))
    older = _path(box.repo, Kind.SKILL, "older")
    older.parent.mkdir()
    older.write_text("mine\n", encoding="utf-8")

    result = _run(renamed, "uninstall", "--local", "-y")
    assert "removed .claude/skills/example/SKILL.md" in result.stdout
    assert not _path(box.repo, Kind.SKILL, "example").parent.exists()
    # An unstamped file at a previous name is nobody's to report.
    assert older.read_text(encoding="utf-8") == "mine\n"
    assert "older" not in result.output


def test_lines_and_the_follow_up_are_left_and_named(box: Sandbox) -> None:
    host = dataclasses.replace(TWO, lines=(ATTR,), after_install=lambda report: None)
    _run(host, "install", "--local")
    result = _run(host, "uninstall", "--local", "-y")
    assert result.exit_code == 0
    assert "left the `docs/index.md` line in .gitattributes" in result.stderr
    assert "whatever `multihost install` set up" in result.stderr
    assert ATTR.text in (box.repo / ".gitattributes").read_text(encoding="utf-8")
    # A named uninstall is about its skills, and says nothing of either.
    _run(host, "install", "--local")
    result = _run(host, "uninstall", "--local", "audit", "-y")
    assert "line in .gitattributes" not in result.stderr
    assert "set up" not in result.stderr


def test_a_failed_removal_is_reported(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(TWO, "install", "--local")

    def refuse(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError("read-only")

    monkeypatch.setattr(Path, "unlink", refuse)
    result = _run(TWO, "uninstall", "--local", "-y")
    assert result.exit_code == 1
    assert "cannot remove: read-only" in result.stderr


# -- the function ------------------------------------------------------------


def test_a_dry_run_reports_and_changes_nothing(box: Sandbox) -> None:
    inst.install(TWO, box.repo, "local")
    report = inst.uninstall(TWO, box.repo, "local", names=["audit"], dry_run=True)
    assert report.dry_run
    assert report.names == ("audit",)
    audit = _path(box.repo, Kind.SKILL, "audit")
    tidy = _path(box.repo, Kind.SKILL, "tidy")
    # One file per harness.
    assert audit in report.removed and len(report.removed) == len(TWO.harnesses)
    assert tidy in report.carried and len(report.carried) == len(TWO.harnesses)
    assert all(path.is_file() for path in report.removed)
    assert not any(inst.is_carried(path, TWO) for path in report.carried)


def test_uncarried_skills_are_only_a_full_installs(box: Sandbox) -> None:
    assert inst.uncarried_skills(TWO, box.repo, ["tidy"]) == []
    inst.install(TWO, box.repo, "local", names=["audit"])
    assert inst.uncarried_skills(TWO, box.repo, ["tidy"]) == []
    # A full install over a carried stub rewrites it without the key.
    inst.install(TWO, box.repo, "local")
    assert inst.uncarried_skills(TWO, box.repo, ["tidy"]) == ["audit"]
    assert inst.uncarried_skills(TWO, box.home, ["tidy"]) == []


def test_the_printed_command_names_the_location() -> None:
    assert TWO.uninstall_command("global") == "multihost uninstall"
    assert TWO.uninstall_command("local", names=["a", "b"]) == (
        "uv run multihost uninstall a b --local"
    )
    local_first = dataclasses.replace(TWO, modes=("local", "global"))
    assert local_first.uninstall_command("global") == "multihost uninstall --global"

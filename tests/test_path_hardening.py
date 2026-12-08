"""Tests for install and check against aliased and odd filesystem states.

One section per finding of the plan that added this file, numbered as there.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from examplehost.cli import HOST as EXAMPLE
from multihost.cli import HOST as MULTI
from solohost.cli import HOST as SOLO
from typer.testing import CliRunner

from pkgskills import artifacts as inst
from pkgskills import cli as cli_mod
from pkgskills.cli import typer_app
from pkgskills.harness import CLAUDE_CODE, CODEX, Kind
from pkgskills.host import ExtraCheck, Host, Line, Mode
from pkgskills.permissions import Level
from pkgskills.testing import Sandbox

runner = CliRunner()

TWO = dataclasses.replace(MULTI, modes=("global", "local"))


def _path(host: Host, kind: Kind, name: str, mode: Mode, box: Sandbox) -> Path:
    harness = CODEX if kind is Kind.SKILL else CLAUDE_CODE
    return inst.artifact_path(host, host.artifact(kind, name), mode, box.repo, harness)


# -- 1. two paths, one file --------------------------------------------------


def test_a_global_install_keeps_a_rule_the_repository_reaches_by_a_link(
    box: Sandbox,
) -> None:
    """The local rules directory is a link to the global one."""
    (box.home / ".claude/rules").mkdir(parents=True)
    (box.repo / ".claude").mkdir()
    (box.repo / ".claude/rules").symlink_to(box.home / ".claude/rules")
    report = inst.install(EXAMPLE, box.repo, "global")
    assert report.removed == ()
    assert _path(EXAMPLE, Kind.RULE, "examplehost", "global", box).is_file()
    rows = inst.check(EXAMPLE, box.repo)
    assert {row.status for row in rows} == {"ok"}


def test_a_global_install_keeps_a_codex_stub_reached_by_a_link(box: Sandbox) -> None:
    (box.home / ".agents").mkdir()
    (box.repo / ".agents").symlink_to(box.home / ".agents")
    report = inst.install(SOLO, box.repo, "global")
    assert report.removed == ()
    assert _path(SOLO, Kind.SKILL, SOLO.skills[0].name, "global", box).is_file()
    assert {row.status for row in inst.check(SOLO, box.repo)} == {"ok"}


def test_an_install_refuses_a_target_that_is_another_artifacts_file(
    box: Sandbox,
) -> None:
    """One skill's directory is a link to another's."""
    inst.install(TWO, box.repo, "local", names=["tidy"])
    tidy = box.repo / ".claude/skills/tidy/SKILL.md"
    before = tidy.read_text()
    (box.repo / ".claude/skills/audit").symlink_to(box.repo / ".claude/skills/tidy")
    for force in (False, True):
        with pytest.raises(inst.ForeignArtifactError) as raised:
            inst.install(TWO, box.repo, "local", names=["audit"], force=force)
        assert str(raised.value).startswith(
            ".claude/skills/audit/SKILL.md: the same file as "
            ".claude/skills/tidy/SKILL.md, reached through a link"
        )
    assert tidy.read_text() == before


def test_a_refusal_raised_without_a_root_names_its_path_in_full() -> None:
    error = inst.ForeignArtifactError(Path("/somewhere/SKILL.md"), "no stamp")
    assert str(error) == "/somewhere/SKILL.md: no stamp"


# -- 2. a previous name that reaches a current file --------------------------


def test_a_previous_name_that_reaches_a_current_stub_removes_nothing(
    box: Sandbox,
) -> None:
    """What a case-insensitive volume does to names that differ only by case."""
    tidy, audit = TWO.skills
    host = dataclasses.replace(
        TWO,
        artifacts=(tidy, dataclasses.replace(audit, previous_names=("Tidy",))),
    )
    inst.install(host, box.repo, "local", names=["tidy"])
    for base in (".claude/skills", ".agents/skills"):
        (box.repo / base / "Tidy").symlink_to(box.repo / base / "tidy")
    report = inst.install(host, box.repo, "local", names=["audit"])
    assert report.renamed == ()
    assert (box.repo / ".claude/skills/tidy/SKILL.md").is_file()
    rows = inst.check(host, box.repo, "local")
    assert "stale" not in {row.status for row in rows}


# -- 3. occupied is not installed --------------------------------------------


@pytest.mark.parametrize("what", ["directory", "dangling"])
def test_a_global_path_that_holds_no_file_is_not_an_install(
    box: Sandbox, what: str
) -> None:
    inst.install(SOLO, box.repo, "local")
    for harness in SOLO.harnesses:
        blocker = inst.artifact_path(SOLO, SOLO.skills[0], "global", box.repo, harness)
        blocker.parent.mkdir(parents=True)
        if what == "directory":
            blocker.mkdir()
        else:
            blocker.symlink_to(box.home / "nowhere")
    assert inst.installed_mode(SOLO, box.repo) == "local"
    local = inst.check(SOLO, box.repo, "local")
    assert {row.status for row in local} == {"ok"}


# -- 4. --force on a directory -----------------------------------------------


def test_a_forced_install_refuses_a_directory_before_writing_anything(
    box: Sandbox,
) -> None:
    blocker = _path(EXAMPLE, Kind.AGENT, "example-reviewer", "local", box)
    blocker.mkdir(parents=True)
    with pytest.raises(inst.ForeignArtifactError) as raised:
        inst.install(EXAMPLE, box.repo, "local", force=True)
    assert "directory" in raised.value.reason
    assert not (box.repo / ".claude/skills").exists()
    result = runner.invoke(typer_app(EXAMPLE), ["install", "--local", "--force"])
    assert result.exit_code == 1
    assert "remove it" in result.output and "--force to replace" not in result.output
    checked = runner.invoke(typer_app(EXAMPLE), ["install", "--local", "--check"])
    assert "overwrite:" not in checked.output
    assert "remove the directory at" in checked.output


# -- 5. a line key that can never match --------------------------------------


@pytest.mark.parametrize("key", [" index ", "#index", "index "])
def test_a_line_key_that_would_never_be_found_is_refused(key: str) -> None:
    line = Line(path=".gitattributes", key=key, value="merge=union")
    with pytest.raises(ValueError, match="key"):
        dataclasses.replace(SOLO, lines=(line,))


# -- 6. line endings ---------------------------------------------------------


def test_appending_a_line_keeps_the_files_line_endings(box: Sandbox) -> None:
    line = Line(path=".gitattributes", key="docs/index.md", value="merge=union")
    path = box.repo / ".gitattributes"
    path.write_bytes(b"*.txt text\r\n*.png binary\r\n")
    assert inst.write_line(line, box.repo).written
    assert path.read_bytes() == (
        b"*.txt text\r\n*.png binary\r\ndocs/index.md merge=union\r\n"
    )
    assert inst.check_line(line, box.repo).status == "ok"
    path.write_bytes(b"*.txt text\r\ndocs/index.md merge=ours\r\n*.png binary\r\n")
    assert inst.write_line(line, box.repo, force=True).written
    assert path.read_bytes() == (
        b"*.txt text\r\ndocs/index.md merge=union\r\n*.png binary\r\n"
    )


# -- 7. permissions through a link -------------------------------------------


def test_local_permissions_refuse_a_link_to_the_user_wide_settings(
    box: Sandbox,
) -> None:
    host = dataclasses.replace(
        SOLO, permissions={Level.assist: ("Bash(git commit:*)",)}
    )
    user_wide = box.home / ".claude/settings.json"
    user_wide.parent.mkdir(parents=True, exist_ok=True)
    user_wide.write_text("{}\n")
    local = box.repo / ".claude/settings.local.json"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.symlink_to(user_wide)
    result = runner.invoke(typer_app(host), ["permissions", "--local", "--apply"])
    assert result.exit_code == 1, result.output
    assert "user-wide" in result.output
    assert user_wide.read_text() == "{}\n"


# -- 8. a flagless check with one harness's copy missing ---------------------


def test_a_missing_copy_is_judged_where_the_other_harness_has_its_own(
    box: Sandbox,
) -> None:
    app = typer_app(TWO)
    runner.invoke(app, ["install", "audit", "--local"])
    (box.repo / ".claude/skills/audit/SKILL.md").unlink()
    result = runner.invoke(app, ["install", "audit", "--check"])
    assert result.exit_code == 1
    assert "missing local  .claude/skills/audit/SKILL.md" in result.output
    assert "repair: uv run multihost install audit --local\n" in result.output
    assert "global" not in result.output


# -- 9. the mode a host's own rows are asked for -----------------------------


def test_both_check_commands_ask_a_one_mode_host_for_the_same_mode(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Mode | None] = []

    def rows(host: Host, root: Path, mode: Mode | None) -> list[ExtraCheck]:
        seen.append(mode)
        return []

    host = dataclasses.replace(MULTI, extra_checks=rows)
    inst.install(host, box.repo, "local")
    runner.invoke(typer_app(host), ["install", "--check"])
    monkeypatch.setattr(cli_mod, "discover", lambda: [host])
    runner.invoke(cli_mod.pkgskills_app, ["check"])
    assert seen == ["local", "local"]


# -- 10. advice a host cannot follow -----------------------------------------


def test_a_global_only_host_off_path_is_not_told_to_use_local(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_mod.shutil, "which", lambda name: None)
    host = dataclasses.replace(SOLO, modes=("global",))
    result = runner.invoke(typer_app(host), ["install"])
    assert "is not on PATH" in result.output
    assert "--local" not in result.output
    both = runner.invoke(typer_app(SOLO), ["install"])
    assert "or re-run with --local" in both.output


def test_a_claude_stub_reached_by_a_link_is_not_shadowed(box: Sandbox) -> None:
    (box.home / ".claude/skills").mkdir(parents=True)
    (box.repo / ".claude").mkdir()
    (box.repo / ".claude/skills").symlink_to(box.home / ".claude/skills")
    inst.install(SOLO, box.repo, "global")
    assert inst.shadowed_skills(SOLO, box.repo) == []
    assert {row.status for row in inst.check(SOLO, box.repo)} == {"ok"}


# -- from the review of this change ------------------------------------------


@pytest.mark.parametrize("force", [False, True])
def test_harness_directories_linked_together_install_again(
    box: Sandbox, force: bool
) -> None:
    """One artifact's copies for two harnesses are the same bytes."""
    (box.home / ".claude/skills").mkdir(parents=True)
    (box.home / ".agents").mkdir()
    (box.home / ".agents/skills").symlink_to(box.home / ".claude/skills")
    inst.install(SOLO, box.repo, "global")
    report = inst.install(SOLO, box.repo, "global", force=force)
    assert len(report.written) == 2
    assert {row.status for row in inst.check(SOLO, box.repo)} == {"ok"}


def test_a_forced_install_still_replaces_stubs_that_are_links_to_one_file(
    box: Sandbox,
) -> None:
    shared = box.home / "shared.md"
    shared.write_text("hand-written\n")
    paths = [
        inst.artifact_path(SOLO, SOLO.skills[0], "global", box.repo, harness)
        for harness in SOLO.harnesses
    ]
    for path in paths:
        path.parent.mkdir(parents=True)
        path.symlink_to(shared)
    inst.install(SOLO, box.repo, "global", force=True)
    assert not any(path.is_symlink() for path in paths)
    assert shared.read_text() == "hand-written\n"


def test_a_check_does_not_print_a_repair_the_install_would_refuse(
    box: Sandbox,
) -> None:
    app = typer_app(TWO)
    runner.invoke(app, ["install", "tidy", "--local"])
    (box.repo / ".claude/skills/audit").symlink_to(box.repo / ".claude/skills/tidy")
    result = runner.invoke(app, ["install", "audit", "--local", "--check"])
    assert result.exit_code == 1
    assert (
        "blocked: .claude/skills/audit/SKILL.md is the same file as "
        ".claude/skills/tidy/SKILL.md, reached through a link"
    ) in result.output
    assert (
        "remove the link if there is one, then run "
        "`uv run multihost install audit --local`"
    ) in result.output
    assert "repair:" not in result.output
    refused = runner.invoke(app, ["install", "audit", "--local"])
    assert refused.exit_code == 1
    assert (
        "cannot write .claude/skills/audit/SKILL.md: the same file as "
        ".claude/skills/tidy/SKILL.md, reached through a link"
    ) in refused.output
    assert "remove the link if there is one, then install again" in refused.output


def test_a_blocked_line_names_the_forced_install_beside_a_foreign_file(
    box: Sandbox,
) -> None:
    _path(EXAMPLE, Kind.AGENT, "example-reviewer", "local", box).mkdir(parents=True)
    rule = _path(EXAMPLE, Kind.RULE, "examplehost", "local", box)
    rule.parent.mkdir(parents=True)
    rule.write_text("hand-written\n")
    result = runner.invoke(typer_app(EXAMPLE), ["install", "--local", "--check"])
    assert "then run `uv run examplehost install --local --force`" in result.output


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"a x\r", b"a x\rk v=1\r"),
        (b"a x\r\nb y\n", b"a x\r\nb y\nk v=1\n"),
        (b"a x\nb y\r\n", b"a x\nb y\r\nk v=1\r\n"),
        (b"a x\r\nb y", b"a x\r\nb y\r\nk v=1\r\n"),
        (b"a x", b"a x\nk v=1\n"),
        (b"", b"k v=1\n"),
    ],
)
def test_an_appended_line_takes_the_ending_of_the_files_last_line(
    box: Sandbox, before: bytes, after: bytes
) -> None:
    line = Line(path="attrs", key="k", value="v=1")
    (box.repo / "attrs").write_bytes(before)
    inst.write_line(line, box.repo)
    assert (box.repo / "attrs").read_bytes() == after

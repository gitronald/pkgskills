"""Tests for an install, and its check, narrowed to named skills."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from examplehost.cli import HOST as EXAMPLE
from multihost.cli import HOST as MULTI
from typer.testing import CliRunner

from pkgskills import artifacts as inst
from pkgskills.cli import typer_app
from pkgskills.harness import CLAUDE_CODE, CODEX, Kind
from pkgskills.host import ExtraCheck, Host, Line, Skill
from pkgskills.testing import Sandbox

runner = CliRunner()

#: Two single-source skills, installable in either mode: the host whose skills
#: do not all belong in the same place.
TWO = dataclasses.replace(MULTI, modes=("global", "local"))

ATTR = Line(path=".gitattributes", key="docs/index.md", value="merge=union")


def _needy(**changes: object) -> Host:
    """The example host, with its skill declaring that it needs the rule."""
    skill, rule, agent = EXAMPLE.artifacts
    assert isinstance(skill, Skill)
    needing = dataclasses.replace(skill, needs=(rule.name,))
    return dataclasses.replace(EXAMPLE, artifacts=(needing, rule, agent), **changes)  # type: ignore[arg-type]


def _local(host: Host, box: Sandbox, kind: Kind, name: str) -> Path:
    return inst.artifact_path(
        host, host.artifact(kind, name), "local", box.repo, CLAUDE_CODE
    )


# -- selection ---------------------------------------------------------------


def test_no_names_selects_everything() -> None:
    assert TWO.select() == TWO.artifacts
    assert TWO.placements() == TWO.placements(())


def test_a_name_selects_that_skill_in_declared_order() -> None:
    assert [art.name for art in TWO.select(["audit"])] == ["audit"]
    assert [art.name for art in TWO.select(["audit", "tidy"])] == ["tidy", "audit"]


def test_a_named_skill_brings_what_it_needs_and_nothing_else() -> None:
    host = _needy()
    assert [(a.kind, a.name) for a in host.select(["example"])] == [
        (Kind.SKILL, "example"),
        (Kind.RULE, "examplehost"),
    ]
    # Without the declaration the name selects the skill alone.
    assert [a.name for a in EXAMPLE.select(["example"])] == ["example"]


def test_an_unknown_name_is_refused_with_the_skills_listed() -> None:
    with pytest.raises(ValueError, match="no skill named 'nope'; its skills: tidy"):
        TWO.select(["tidy", "nope"])
    # A rule's name is not a skill's, and neither is a dispatcher's source.
    for name in ("examplehost", "add"):
        with pytest.raises(ValueError, match="its skills: example"):
            EXAMPLE.select([name])


def test_a_need_has_to_name_a_declared_rule_or_agent() -> None:
    skill = EXAMPLE.skills[0]
    for need in ("absent", skill.name):
        with pytest.raises(ValueError, match=f"needs {need!r}, which is not a rule"):
            dataclasses.replace(
                EXAMPLE,
                artifacts=(
                    dataclasses.replace(skill, needs=(need,)),
                    *EXAMPLE.artifacts[1:],
                ),
            )


def test_commands_carry_the_names_after_the_options() -> None:
    assert TWO.install_command("local", force=True, names=["audit"]) == (
        "uv run multihost install --local --force audit"
    )
    assert TWO.check_command("global", names=["tidy", "audit"]) == (
        "multihost install --check tidy audit"
    )


# -- install -----------------------------------------------------------------


def test_a_named_install_writes_that_skill_alone(box: Sandbox) -> None:
    report = inst.install(TWO, box.repo, "local", names=["audit"])
    assert report.names == ("audit",)
    assert report.written == (
        box.repo / ".claude/skills/audit/SKILL.md",
        box.repo / ".agents/skills/audit/SKILL.md",
    )
    assert not (box.repo / ".claude/skills/tidy").exists()
    assert not (box.home / ".claude").exists()


def test_a_named_install_brings_the_needed_rule_but_not_the_agent(
    box: Sandbox,
) -> None:
    host = _needy()
    inst.install(host, box.repo, "local", names=["example"])
    assert _local(host, box, Kind.SKILL, "example").is_file()
    assert _local(host, box, Kind.RULE, "examplehost").is_file()
    assert not _local(host, box, Kind.AGENT, "example-reviewer").exists()


def test_a_named_install_leaves_lines_and_the_hook_to_a_full_one(
    box: Sandbox,
) -> None:
    seen: list[inst.InstallReport] = []
    host = _needy(lines=(ATTR,), after_install=seen.append)
    report = inst.install(host, box.repo, "local", names=["example"])
    assert report.lines == () and not seen
    assert not (box.repo / ".gitattributes").exists()
    inst.install(host, box.repo, "local")
    assert len(seen) == 1 and seen[0].names == ()
    assert (box.repo / ".gitattributes").is_file()


def test_an_unknown_name_writes_nothing(box: Sandbox) -> None:
    with pytest.raises(ValueError, match="no skill named"):
        inst.install(TWO, box.repo, "local", names=["nope"])
    assert not (box.repo / ".claude").exists()


def test_the_guard_looks_only_at_what_is_named(box: Sandbox) -> None:
    foreign = box.repo / ".claude/skills/tidy/SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("hand written\n")
    inst.install(TWO, box.repo, "local", names=["audit"])
    assert foreign.read_text() == "hand written\n"
    with pytest.raises(inst.ForeignArtifactError):
        inst.install(TWO, box.repo, "local", names=["tidy"])


def test_a_named_install_cleans_previous_names_of_the_named_skill_only(
    box: Sandbox,
) -> None:
    tidy, audit = TWO.skills
    host = dataclasses.replace(
        TWO,
        artifacts=(
            dataclasses.replace(tidy, previous_names=("neaten",)),
            dataclasses.replace(audit, previous_names=("inspect",)),
        ),
    )
    # A stamped stub at each old name, as an earlier release left it.
    inst.install(TWO, box.repo, "local")
    skills = box.repo / ".claude/skills"
    (skills / "tidy").rename(skills / "neaten")
    (skills / "audit").rename(skills / "inspect")
    report = inst.install(host, box.repo, "local", names=["audit"])
    assert {path.parent.name for path in report.renamed} == {"inspect"}
    assert (box.repo / ".claude/skills/neaten/SKILL.md").is_file()


# -- a stub a repository carries on purpose ----------------------------------


def test_a_carried_stub_survives_a_global_install_run_in_its_repository(
    box: Sandbox,
) -> None:
    inst.install(TWO, box.repo, "local", names=["audit"])
    carried = box.repo / ".claude/skills/audit/SKILL.md"
    codex = box.repo / ".agents/skills/audit/SKILL.md"
    report = inst.install(TWO, box.repo, "global")
    # Claude Code's global skill shadows the stub, so it is inert and stays.
    # Codex loads both, so its copy is a live duplicate and goes.
    assert report.removed == (codex,)
    assert carried.is_file()
    rows = inst.check(TWO, box.repo, names=["audit"])
    assert {(row.mode, row.harness.name): row.status for row in rows} == {
        ("global", "claude-code"): "ok",
        ("global", "codex"): "ok",
        ("local", "claude-code"): "ok",
    }


def test_a_named_global_install_removes_stale_copies_of_the_named_skill_only(
    box: Sandbox,
) -> None:
    inst.install(TWO, box.repo, "local")
    report = inst.install(TWO, box.repo, "global", names=["audit"])
    assert report.removed == (box.repo / ".agents/skills/audit/SKILL.md",)
    assert (box.repo / ".agents/skills/tidy/SKILL.md").is_file()


def test_shadowed_stubs_are_reported_for_the_named_skills_only(box: Sandbox) -> None:
    inst.install(TWO, box.repo, "global")
    report = inst.install(TWO, box.repo, "local", names=["audit"])
    assert report.shadowed == (box.repo / ".claude/skills/audit/SKILL.md",)
    inst.install(TWO, box.repo, "local")
    assert len(inst.shadowed_skills(TWO, box.repo)) == 2
    assert len(inst.shadowed_skills(TWO, box.repo, names=["tidy"])) == 1


# -- check -------------------------------------------------------------------


def test_a_named_check_judges_that_skill_and_a_full_one_everything(
    box: Sandbox,
) -> None:
    inst.install(TWO, box.repo, "local", names=["audit"])
    named = inst.check(TWO, box.repo, "local", names=["audit"])
    assert [(row.artifact.name, row.status) for row in named] == [
        ("audit", "ok"),
        ("audit", "ok"),
    ]
    full = inst.check(TWO, box.repo, "local")
    assert {(row.artifact.name, row.status) for row in full} == {
        ("tidy", "missing"),
        ("audit", "ok"),
    }


def test_a_named_check_still_reports_a_stub_that_was_deleted(box: Sandbox) -> None:
    inst.install(TWO, box.repo, "local", names=["audit"])
    (box.repo / ".claude/skills/audit/SKILL.md").unlink()
    rows = inst.check(TWO, box.repo, "local", names=["audit"])
    assert [(row.harness, row.status) for row in rows] == [
        (CLAUDE_CODE, "missing"),
        (CODEX, "ok"),
    ]


def test_a_named_check_judges_what_the_skill_needs(box: Sandbox) -> None:
    host = _needy()
    inst.install(host, box.repo, "local", names=["example"])
    _local(host, box, Kind.RULE, "examplehost").unlink()
    rows = inst.check(host, box.repo, "local", names=["example"])
    assert {(row.artifact.kind, row.status) for row in rows} == {
        (Kind.SKILL, "ok"),
        (Kind.RULE, "missing"),
    }


# -- the command -------------------------------------------------------------


def test_the_command_installs_and_checks_by_name(box: Sandbox) -> None:
    app = typer_app(TWO)
    result = runner.invoke(app, ["install", "--local", "audit"])
    assert result.exit_code == 0, result.output
    assert "wrote .claude/skills/audit/SKILL.md" in result.output
    assert "tidy" not in result.output
    assert runner.invoke(app, ["install", "--local", "--check", "audit"]).exit_code == 0
    # The name may come before the options, and more names may follow.
    assert runner.invoke(app, ["install", "audit", "--local", "--check"]).exit_code == 0
    both = runner.invoke(app, ["install", "--local", "--check", "audit", "tidy"])
    assert both.exit_code == 1
    # The repair names only the skill with something to repair.
    assert "repair: uv run multihost install --local tidy\n" in both.output


def test_a_name_given_twice_is_one_name(box: Sandbox) -> None:
    result = runner.invoke(
        typer_app(TWO), ["install", "--local", "--check", "audit", "audit"]
    )
    assert result.exit_code == 1
    assert "repair: uv run multihost install --local audit\n" in result.output


def test_a_repair_names_only_the_skills_failing_in_its_mode(box: Sandbox) -> None:
    """A skill healthy where it sits is not sent to the other location."""
    app = typer_app(TWO)
    runner.invoke(app, ["install", "--local", "tidy"])
    runner.invoke(app, ["install", "--global", "audit"])
    stub = inst.artifact_path(
        TWO, TWO.artifact(Kind.SKILL, "audit"), "global", box.repo, CLAUDE_CODE
    )
    stub.write_text(stub.read_text() + "edited\n")
    result = runner.invoke(app, ["install", "--check", "tidy", "audit"])
    assert result.exit_code == 1
    assert "repair: multihost install audit\n" in result.output
    assert "install --local" not in result.output


def test_a_local_install_under_a_global_one_does_not_say_to_remove_the_stub(
    box: Sandbox,
) -> None:
    app = typer_app(TWO)
    runner.invoke(app, ["install", "--global"])
    result = runner.invoke(app, ["install", "--local", "audit"])
    assert result.exit_code == 0, result.output
    assert "a global copy shadows the per-repo stub" in result.output
    assert "Keep the stub if the repository carries it" in result.output


def test_the_command_with_no_name_installs_everything(box: Sandbox) -> None:
    app = typer_app(TWO)
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    assert (box.repo / ".claude/skills/tidy/SKILL.md").is_file()
    assert (box.repo / ".claude/skills/audit/SKILL.md").is_file()


def test_the_command_refuses_an_unknown_name_before_writing(box: Sandbox) -> None:
    app = typer_app(TWO)
    for args in (["install", "--local", "nope"], ["install", "--check", "nope"]):
        result = runner.invoke(app, args)
        assert result.exit_code == 1
        assert "multihost has no skill named 'nope'; its skills: tidy, audit" in (
            result.output
        )
    assert not (box.repo / ".claude").exists()


def test_a_full_check_points_at_the_named_one_when_skills_are_partly_there(
    box: Sandbox,
) -> None:
    app = typer_app(TWO)
    runner.invoke(app, ["install", "--local", "audit"])
    result = runner.invoke(app, ["install", "--check"])
    assert result.exit_code == 1
    assert (
        "note: 1 of 2 skills are not installed; to check only the ones this "
        "repository carries: `uv run multihost install --local --check audit`"
    ) in result.output
    # A named check has no such note, and neither does a check with nothing
    # installed or with everything installed.
    named = runner.invoke(app, ["install", "--check", "audit"])
    assert named.exit_code == 0 and "to check only" not in named.output
    runner.invoke(app, ["install", "--local"])
    assert "to check only" not in runner.invoke(app, ["install", "--check"]).output


def test_a_full_check_with_nothing_installed_has_no_note(box: Sandbox) -> None:
    result = runner.invoke(typer_app(TWO), ["install", "--check"])
    assert result.exit_code == 1 and "to check only" not in result.output


def test_a_named_check_skips_lines_and_the_hosts_own_rows(box: Sandbox) -> None:
    def extra(host: Host, root: Path, mode: object) -> list[ExtraCheck]:
        return [ExtraCheck("hook wiring", "missing", gates=True)]

    host = _needy(lines=(ATTR,), extra_checks=extra)
    app = typer_app(host)
    assert runner.invoke(app, ["install", "--local", "example"]).exit_code == 0
    named = runner.invoke(app, ["install", "--local", "--check", "example"])
    assert named.exit_code == 0, named.output
    assert ".gitattributes" not in named.output
    assert "hook wiring" not in named.output
    full = runner.invoke(app, ["install", "--local", "--check"])
    assert full.exit_code == 1
    assert ".gitattributes" in full.output and "hook wiring" in full.output


def test_a_global_install_missing_a_skill_gets_a_repair_and_no_note(
    box: Sandbox,
) -> None:
    """Nothing is carried there: the install is out of date, not narrowed."""
    app = typer_app(TWO)
    runner.invoke(app, ["install", "--global", "audit"])
    result = runner.invoke(app, ["install", "--check"])
    assert result.exit_code == 1
    assert "repair: multihost install\n" in result.output
    assert "to check only" not in result.output


def test_a_need_that_names_two_artifacts_is_refused() -> None:
    skill, rule, agent = EXAMPLE.artifacts
    assert isinstance(skill, Skill)
    twin = dataclasses.replace(rule, name=agent.name)
    needing = dataclasses.replace(skill, needs=(agent.name,))
    with pytest.raises(ValueError, match="names more than one rule or agent"):
        dataclasses.replace(EXAMPLE, artifacts=(needing, twin, agent))


def test_the_printed_mode_follows_a_carried_stub_until_a_global_install(
    box: Sandbox,
) -> None:
    """A clone with only the carried stub prints the commands that stub uses."""
    inst.install(TWO, box.repo, "local", names=("audit",))
    assert inst.installed_mode(TWO, box.repo) == "local"
    inst.install(TWO, box.repo, "global")
    assert inst.installed_mode(TWO, box.repo) == "global"

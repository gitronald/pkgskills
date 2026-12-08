"""Tests for an install, and its check, narrowed to named skills."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from examplehost.cli import HOST as EXAMPLE
from multihost.cli import HOST as MULTI
from typer.testing import CliRunner

from pkgskills import artifacts as inst
from pkgskills import cli as cli_mod
from pkgskills.cli import typer_app
from pkgskills.harness import CLAUDE_CODE, CODEX, Kind
from pkgskills.host import ExtraCheck, Host, Line, Skill
from pkgskills.rendering import render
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


def test_commands_carry_the_names_before_the_options() -> None:
    assert TWO.install_command("local", force=True, names=["audit"]) == (
        "uv run multihost install audit --local --force"
    )
    assert TWO.check_command("global", names=["tidy", "audit"]) == (
        "multihost install tidy audit --check"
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
    # Both were written by a named install, so the repository carries them:
    # the shadowed Claude Code stub and the Codex copy loaded beside the global.
    assert report.removed == ()
    assert carried.is_file() and codex.is_file()
    rows = inst.check(TWO, box.repo, names=["audit"])
    assert {row.status for row in rows} == {"ok"}
    assert len(rows) == 4
    assert inst.doubled_carried(TWO, box.repo) == [codex]


def test_a_full_local_install_is_still_removed_by_a_global_one(box: Sandbox) -> None:
    """Only a named install marks a copy as carried."""
    inst.install(TWO, box.repo, "local")
    codex = box.repo / ".agents/skills/audit/SKILL.md"
    assert not inst.is_carried(codex, TWO)
    report = inst.install(TWO, box.repo, "global")
    assert codex in report.removed
    assert inst.doubled_carried(TWO, box.repo) == []


def test_a_carried_needed_rule_survives_a_global_install_and_is_not_stale(
    box: Sandbox,
) -> None:
    host = _needy()
    inst.install(host, box.repo, "local", names=["example"])
    rule = _local(host, box, Kind.RULE, "examplehost")
    assert inst.is_carried(rule, host)
    report = inst.install(host, box.repo, "global")
    assert rule not in report.removed and rule.is_file()
    rows = inst.check(host, box.repo, names=["example"])
    assert {row.status for row in rows} == {"ok"}
    assert rule in inst.doubled_carried(host, box.repo, names=["example"])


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
    result = runner.invoke(app, ["install", "audit", "--local"])
    assert result.exit_code == 0, result.output
    assert "wrote .claude/skills/audit/SKILL.md" in result.output
    assert "tidy" not in result.output
    assert runner.invoke(app, ["install", "audit", "--local", "--check"]).exit_code == 0
    # The name may come before the options, and more names may follow.
    assert runner.invoke(app, ["install", "audit", "--local", "--check"]).exit_code == 0
    both = runner.invoke(app, ["install", "audit", "tidy", "--local", "--check"])
    assert both.exit_code == 1
    # The repair names only the skill with something to repair.
    assert "repair: uv run multihost install tidy --local\n" in both.output


def test_a_name_given_twice_is_one_name(box: Sandbox) -> None:
    result = runner.invoke(
        typer_app(TWO), ["install", "audit", "audit", "--local", "--check"]
    )
    assert result.exit_code == 1
    assert "repair: uv run multihost install audit --local\n" in result.output


def test_a_repair_names_only_the_skills_failing_in_its_mode(box: Sandbox) -> None:
    """A skill healthy where it sits is not sent to the other location."""
    app = typer_app(TWO)
    runner.invoke(app, ["install", "tidy", "--local"])
    runner.invoke(app, ["install", "audit", "--global"])
    stub = inst.artifact_path(
        TWO, TWO.artifact(Kind.SKILL, "audit"), "global", box.repo, CLAUDE_CODE
    )
    stub.write_text(stub.read_text() + "edited\n")
    result = runner.invoke(app, ["install", "tidy", "audit", "--check"])
    assert result.exit_code == 1
    assert "repair: multihost install audit\n" in result.output
    assert "install --local" not in result.output


def test_a_local_install_under_a_global_one_does_not_say_to_remove_the_stub(
    box: Sandbox,
) -> None:
    app = typer_app(TWO)
    runner.invoke(app, ["install", "--global"])
    result = runner.invoke(app, ["install", "audit", "--local"])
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
    for args in (["install", "nope", "--local"], ["install", "nope", "--check"]):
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
    runner.invoke(app, ["install", "audit", "--local"])
    result = runner.invoke(app, ["install", "--check"])
    assert result.exit_code == 1
    assert (
        "note: 1 of 2 skills are not installed; to check only the ones this "
        "repository carries: `uv run multihost install audit --local --check`"
    ) in result.output
    # A named check has no such note, and neither does a check with nothing
    # installed or with everything installed.
    named = runner.invoke(app, ["install", "audit", "--check"])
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
    assert runner.invoke(app, ["install", "example", "--local"]).exit_code == 0
    named = runner.invoke(app, ["install", "example", "--local", "--check"])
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
    runner.invoke(app, ["install", "audit", "--global"])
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


# -- the stub of a named install ---------------------------------------------


def test_a_named_stub_checks_and_repairs_itself_by_name(box: Sandbox) -> None:
    inst.install(TWO, box.repo, "local", names=["audit"])
    stub = (box.repo / ".claude/skills/audit/SKILL.md").read_text()
    assert 'pkgskills-scope: "named"' in stub
    assert "uv run multihost install audit --local --check\n" in stub
    assert "run `uv run multihost install audit --local`" in stub
    # The command the stub prints passes in the repository that carries it.
    result = runner.invoke(typer_app(TWO), ["install", "audit", "--local", "--check"])
    assert result.exit_code == 0, result.output


def test_a_full_install_writes_the_stub_it_always_did(box: Sandbox) -> None:
    inst.install(TWO, box.repo, "local")
    stub = (box.repo / ".claude/skills/audit/SKILL.md").read_text()
    assert "pkgskills-scope" not in stub
    assert "uv run multihost install --local --check\n" in stub
    rule = render(EXAMPLE, EXAMPLE.rules[0], "local")
    assert "pkgskills-scope" not in rule
    assert 'pkgskills-scope: "named"' in render(
        EXAMPLE, EXAMPLE.rules[0], "local", named=True
    )


def test_a_file_is_judged_against_the_render_its_stamp_names(box: Sandbox) -> None:
    """Neither check calls the other kind of install drifted."""
    inst.install(TWO, box.repo, "local", names=["audit"])
    full = inst.check(TWO, box.repo, "local")
    assert {r.status for r in full if r.artifact.name == "audit"} == {"ok"}
    inst.install(TWO, box.repo, "local")
    named = inst.check(TWO, box.repo, "local", names=["audit"])
    assert {row.status for row in named} == {"ok"}
    # And an edit to a carried stub still drifts.
    inst.install(TWO, box.repo, "local", names=["audit"])
    stub = box.repo / ".claude/skills/audit/SKILL.md"
    stub.write_text(stub.read_text() + "edited\n")
    assert "drifted" in {r.status for r in inst.check(TWO, box.repo, names=["audit"])}


def test_a_hand_added_scope_key_on_another_hosts_file_is_not_carried(
    box: Sandbox,
) -> None:
    inst.install(TWO, box.repo, "local", names=["audit"])
    stub = box.repo / ".claude/skills/audit/SKILL.md"
    assert inst.is_carried(stub, TWO)
    assert not inst.is_carried(stub, EXAMPLE)
    assert not inst.is_carried(box.repo / "absent.md", TWO)


# -- printing by the skill's own mode ----------------------------------------


def test_a_skill_prints_with_the_prefix_its_own_stub_uses(box: Sandbox) -> None:
    """One skill carried locally beside a global install of another."""
    inst.install(TWO, box.repo, "global", names=["tidy"])
    inst.install(TWO, box.repo, "local", names=["audit"])
    audit = TWO.artifact(Kind.SKILL, "audit")
    tidy = TWO.artifact(Kind.SKILL, "tidy")
    assert inst.installed_mode(TWO, box.repo) == "global"
    assert inst.installed_mode(TWO, box.repo, audit) == "local"
    assert inst.printing_mode(TWO, box.repo, audit) == "local"
    assert inst.printing_mode(TWO, box.repo, tidy) == "global"


def test_an_artifact_installed_nowhere_resolves_as_the_host_does(
    box: Sandbox,
) -> None:
    audit = TWO.artifact(Kind.SKILL, "audit")
    assert inst.installed_mode(TWO, box.repo, audit) is None
    inst.install(TWO, box.repo, "local", names=["tidy"])
    assert inst.installed_mode(TWO, box.repo, audit) == "local"


# -- the cross-host check ----------------------------------------------------


def test_the_cross_host_check_judges_what_a_carrying_repository_holds(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_mod, "discover", lambda: [TWO])
    monkeypatch.chdir(box.repo)
    inst.install(TWO, box.repo, "local", names=["audit"])
    result = runner.invoke(cli_mod.pkgskills_app, ["check"])
    assert result.exit_code == 0, result.output
    assert "tidy" not in result.output
    # A repository with a full install missing a stub is not a carrying one.
    inst.install(TWO, box.repo, "local")
    (box.repo / ".claude/skills/tidy/SKILL.md").unlink()
    result = runner.invoke(cli_mod.pkgskills_app, ["check"])
    assert result.exit_code == 1
    assert "missing" in result.output and "skills/tidy/SKILL.md" in result.output


def test_a_check_notes_a_carried_copy_a_global_one_loads_beside(
    box: Sandbox,
) -> None:
    app = typer_app(TWO)
    runner.invoke(app, ["install", "audit", "--local"])
    runner.invoke(app, ["install", "--global"])
    result = runner.invoke(app, ["install", "audit", "--check"])
    assert result.exit_code == 0, result.output
    assert (
        "note: a global copy loads beside the carried per-repo copy at "
        ".agents/skills/audit/SKILL.md"
    ) in result.output
    assert "stale" not in result.output


def test_the_cross_host_check_is_full_once_every_skill_is_present(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A carried file must not hide a missing rule, agent, or line."""
    host = dataclasses.replace(EXAMPLE, lines=(ATTR,))
    monkeypatch.setattr(cli_mod, "discover", lambda: [host])
    monkeypatch.chdir(box.repo)
    inst.install(host, box.repo, "local")
    inst.install(host, box.repo, "local", names=["example"])
    assert cli_mod._carried_names(host, box.repo) == ()
    assert runner.invoke(cli_mod.pkgskills_app, ["check"]).exit_code == 0
    _local(host, box, Kind.RULE, "examplehost").unlink()
    result = runner.invoke(cli_mod.pkgskills_app, ["check"])
    assert result.exit_code == 1
    assert "rules/examplehost.md" in result.output


def test_the_cross_host_check_reads_a_named_global_install_from_any_root(
    box: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_mod, "discover", lambda: [TWO])
    inst.install(TWO, box.repo, "global", names=["audit"])
    assert cli_mod._carried_names(TWO, box.repo) == ("audit",)
    assert cli_mod._carried_names(TWO, box.home) == ("audit",)
    monkeypatch.chdir(box.repo)
    assert runner.invoke(cli_mod.pkgskills_app, ["check"]).exit_code == 0


def test_a_named_install_leaves_a_full_installs_file_without_the_key(
    box: Sandbox,
) -> None:
    """Repairing one stub of a full install by name does not make it carried."""
    inst.install(TWO, box.repo, "local")
    stub = box.repo / ".claude/skills/audit/SKILL.md"
    stub.write_text(stub.read_text() + "edited\n")
    inst.install(TWO, box.repo, "local", names=["audit"])
    assert not inst.is_carried(stub, TWO)
    assert {row.status for row in inst.check(TWO, box.repo, "local")} == {"ok"}
    # And a full install over a carried file writes it without the key.
    stub.unlink()
    inst.install(TWO, box.repo, "local", names=["audit"])
    assert inst.is_carried(stub, TWO)
    inst.install(TWO, box.repo, "local")
    assert not inst.is_carried(stub, TWO)


def test_a_doc_prints_with_the_prefix_of_the_skill_it_names(box: Sandbox) -> None:
    owned = tuple(
        dataclasses.replace(doc, skill=doc.name.split("/")[0]) for doc in TWO.docs
    )
    host = dataclasses.replace(TWO, docs=owned)
    inst.install(host, box.repo, "global", names=["audit"])
    inst.install(host, box.repo, "local", names=["tidy"])
    # The host as a whole resolves to global; the doc follows its own skill.
    assert inst.printing_mode(host, box.repo) == "global"
    owned_doc = runner.invoke(typer_app(host), ["doc", "tidy/fields"])
    assert "`uv run multihost install --check`" in owned_doc.output
    unowned = runner.invoke(typer_app(TWO), ["doc", "tidy/fields"])
    assert "`multihost install --check`" in unowned.output
    with pytest.raises(ValueError, match="no skill named 'nope'"):
        dataclasses.replace(TWO, docs=(dataclasses.replace(TWO.docs[0], skill="nope"),))

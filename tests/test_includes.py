"""Tests for shared fragments: `{{include <path>}}` lines in a prompt body."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from examplehost.cli import HOST as EXAMPLE
from multihost.cli import HOST as MULTI
from solohost.cli import HOST as SOLO
from typer.testing import CliRunner

from pkgskills import (
    Agent,
    Doc,
    Host,
    Rule,
    Skill,
    SpecError,
    check,
    install,
    typer_app,
    uninstall,
)
from pkgskills.frontmatter import split_frontmatter
from pkgskills.rendering import doc_body, render_copy, render_prompt, skill_body
from pkgskills.testing import (
    Sandbox,
    assert_includes_resolve,
    assert_prompt_commands,
    prompt_commands,
)

SKILL = "---\nname: one\ndescription: Does one thing.\n---\n\n"
STEP = "Run `{cli} skill one` first.\n\nThen stop.\n\n"

MakeHost = Callable[[dict[str, str]], Host]


@pytest.fixture
def prompts(tmp_path: Path) -> Path:
    """The prompts directory of the package `make` writes."""
    return tmp_path / "src" / "fragmenthost" / "prompts"


@pytest.fixture
def make(prompts: Path, monkeypatch: pytest.MonkeyPatch) -> MakeHost:
    """Write a host package holding the given files, one of each kind declared."""

    def build(files: dict[str, str]) -> Host:
        defaults = {
            "one/SKILL.md": SKILL + "one\n",
            "doc.md": "doc\n",
            "rule.md": "rule\n",
            "agent.md": "---\nname: helper\ndescription: Helps.\n---\n\nagent\n",
        }
        for path, text in (defaults | files).items():
            target = prompts / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        for package in (prompts.parent, prompts):
            (package / "__init__.py").touch()
        for name in ("fragmenthost", "fragmenthost.prompts"):
            monkeypatch.delitem(sys.modules, name, raising=False)
        monkeypatch.syspath_prepend(str(prompts.parents[1]))
        return Host(
            dist="fragmenthost",
            cli="fragmenthost",
            prompts="fragmenthost.prompts",
            version="1.0.0",
            render_cli=True,
            artifacts=(
                Skill(name="one", sources=("one/SKILL.md",)),
                Rule(name="rule", source="rule.md"),
                Agent(name="helper", source="agent.md"),
            ),
            docs=(Doc(name="doc", source="doc.md"),),
        )

    return build


def body(host: Host) -> str:
    skill = host.skills[0]
    return skill_body(host, skill, skill.sources[0], "local")


def rules_broken(host: Host) -> list[tuple[str, str]]:
    """The place and rule of each violation the skill body raises."""
    with pytest.raises(SpecError) as exc:
        body(host)
    return [(v.where, v.rule) for v in exc.value.violations]


def test_a_fragment_replaces_its_line_and_renders_cli(make: MakeHost) -> None:
    host = make(
        {
            "one/SKILL.md": SKILL + "Before.\n\n{{include shared/step.md}}\n\nAfter.\n",
            "shared/step.md": STEP,
        }
    )
    assert body(host) == (
        "Before.\n\nRun `uv run fragmenthost skill one` first.\n\n"
        "Then stop.\n\nAfter.\n"
    )


def test_every_kind_of_body_composes_the_same_way(make: MakeHost) -> None:
    line = "{{include shared/step.md}}\n"
    agent = "---\nname: helper\ndescription: Helps.\n---\n\n"
    host = make(
        {
            "one/SKILL.md": SKILL + line,
            "doc.md": line,
            "rule.md": line,
            "agent.md": agent + line,
            "shared/step.md": STEP,
        }
    )
    expected = "Run `fragmenthost skill one` first.\n\nThen stop.\n"
    skill = host.skills[0]
    assert skill_body(host, skill, skill.sources[0], "global") == expected
    assert doc_body(host, host.docs[0], "global") == expected
    for art in (host.rules[0], host.agents[0]):
        _, installed = split_frontmatter(render_copy(host, art, "global"))
        assert installed.strip() + "\n" == expected
        assert render_copy(host, art, "global", stamp=False).endswith(expected)


def test_frontmatter_is_never_expanded(make: MakeHost) -> None:
    rule = '---\nnote: "{{include shared/none.md}}"\n---\nrule\n'
    host = make({"rule.md": rule})
    assert_includes_resolve(host)
    assert "{{include shared/none.md}}" in render_copy(host, host.rules[0], "local")


@pytest.mark.parametrize(
    ("line", "rule"),
    [
        ("{{include shared/none.md}}", "include-missing"),
        ("{{include shared}}", "include-missing"),
        ("{{include ../__init__.py}}", "include-outside-prompts"),
        ("{{include shared/../../__init__.py}}", "include-outside-prompts"),
        ("{{include /etc/hostname}}", "include-outside-prompts"),
        ("{{include shared/meta.md}}", "include-frontmatter"),
        ("{{include shared/nested.md}}", "include-nested"),
        ("  {{include shared/step.md}}", "include-malformed"),
        ("First {{include shared/step.md}}", "include-malformed"),
        ("{{include shared/step.md}} then", "include-malformed"),
        ("{{ include shared/step.md }}", "include-malformed"),
        ("{{include}}", "include-malformed"),
        ("{{include: shared/step.md}}", "include-malformed"),
        ("{{include shared/two words.md}}", "include-malformed"),
    ],
)
def test_an_include_that_does_not_resolve_is_refused(
    line: str, rule: str, make: MakeHost
) -> None:
    host = make(
        {
            "one/SKILL.md": SKILL + f"text\n{line}\n",
            "shared/step.md": STEP,
            "shared/meta.md": "---\nname: x\n---\ntext\n",
            "shared/nested.md": "{{include shared/step.md}}\n",
        }
    )
    # The line is the file's own, counted past the frontmatter.
    assert rules_broken(host) == [("one/SKILL.md:7", rule)]


def test_a_fragment_opening_with_a_rule_is_told_how_to_keep_it(
    make: MakeHost,
) -> None:
    line = "{{include shared/ruled.md}}\n"
    ruled = "---\ntext\n\n---\nmore\n"
    skill = {"one/SKILL.md": SKILL + line}
    host = make(skill | {"shared/ruled.md": ruled})
    with pytest.raises(SpecError, match=r"write a horizontal rule there as `\*\*\*`"):
        body(host)
    fixed = ruled.replace("---", "***", 1)
    assert body(make(skill | {"shared/ruled.md": fixed})) == fixed


def test_every_broken_include_in_a_body_is_named(make: MakeHost) -> None:
    host = make({"one/SKILL.md": SKILL + "{{include a.md}}\n\n{{include b.md}}\n"})
    assert rules_broken(host) == [
        ("one/SKILL.md:6", "include-missing"),
        ("one/SKILL.md:8", "include-missing"),
    ]


def test_a_quoted_template_include_is_not_a_directive(make: MakeHost) -> None:
    line = '{{ include "chart.labels" . }}'
    assert body(make({"one/SKILL.md": SKILL + line + "\n"})) == line + "\n"


def test_render_prompt_has_no_host_to_read_a_fragment_from() -> None:
    assert render_prompt("{{include a.md}}") == "{{include a.md}}\n"


def test_editing_a_fragment_drifts_the_copy_and_not_the_stub(
    make: MakeHost, prompts: Path, box: Sandbox
) -> None:
    line = "{{include shared/step.md}}\n"
    host = make({"one/SKILL.md": SKILL + line, "rule.md": line, "shared/step.md": STEP})

    def statuses() -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        for result in check(host, box.repo, "local"):
            found.setdefault(result.artifact.name, set()).add(result.status)
        return found

    install(host, box.repo, "local")
    assert statuses() == {"one": {"ok"}, "rule": {"ok"}, "helper": {"ok"}}
    (prompts / "shared/step.md").write_text("Changed.\n", encoding="utf-8")
    assert statuses() == {"one": {"ok"}, "rule": {"drifted"}, "helper": {"ok"}}
    install(host, box.repo, "local")
    assert statuses()["rule"] == {"ok"}


@pytest.mark.parametrize("command", ["skill", "doc", "rule", "agent"])
def test_printing_a_broken_include_says_why_and_exits(
    command: str, make: MakeHost, box: Sandbox
) -> None:
    line = "{{include shared/none.md}}\n"
    host = make(
        {
            "one/SKILL.md": SKILL + line,
            "doc.md": line,
            "rule.md": line,
            "agent.md": "---\nname: helper\ndescription: Helps.\n---\n" + line,
        }
    )
    result = CliRunner().invoke(typer_app(host), [command])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert result.stdout == ""
    assert "[include-missing]" in result.stderr


def files(root: Path) -> dict[str, str]:
    """Every file under ``root`` and its text."""
    return {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for path in root.rglob("*")
        if path.is_file()
    }


def test_install_with_a_broken_include_writes_nothing(
    make: MakeHost, box: Sandbox
) -> None:
    line = "{{include shared/none.md}}\n"
    agent = "---\nname: helper\ndescription: Helps.\n---\n"
    host = make({"rule.md": line, "agent.md": agent + line})
    before = files(box.repo)
    with pytest.raises(SpecError) as exc:
        install(host, box.repo, "local")
    # Both are named, so the author sees every one at once.
    assert [v.where for v in exc.value.violations] == ["rule.md:1", "agent.md:5"]
    assert files(box.repo) == before


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_named_uninstall_with_a_broken_include_removes_nothing(
    dry_run: bool, make: MakeHost, prompts: Path, box: Sandbox
) -> None:
    two = Skill(name="two", sources=("two/SKILL.md",), needs=("rule",))
    text = SKILL.replace("name: one", "name: two") + "two\n"
    host = make({"two/SKILL.md": text})
    host = replace(host, artifacts=(*host.artifacts, two))
    install(host, box.repo, "local")
    before = files(box.repo)
    (prompts / "rule.md").write_text("{{include shared/none.md}}\n", encoding="utf-8")
    with pytest.raises(SpecError):
        uninstall(host, box.repo, "local", names=["one"], dry_run=dry_run)
    assert files(box.repo) == before


@pytest.mark.parametrize(
    "args",
    [
        ["install", "--local"],
        ["install", "--check"],
        ["uninstall", "one", "--local"],
        ["uninstall", "one", "--local", "--yes"],
    ],
)
def test_a_broken_include_is_a_reason_and_not_a_traceback(
    args: list[str], make: MakeHost, prompts: Path, box: Sandbox
) -> None:
    two = Skill(name="two", sources=("two/SKILL.md",), needs=("rule",))
    text = SKILL.replace("name: one", "name: two") + "two\n"
    host = make({"two/SKILL.md": text})
    host = replace(host, artifacts=(*host.artifacts, two))
    install(host, box.repo, "local")
    (prompts / "rule.md").write_text("{{include shared/none.md}}\n", encoding="utf-8")
    result = CliRunner().invoke(typer_app(host), args)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "[include-missing]" in result.stderr


def test_assert_includes_resolve_reports_every_prompt(make: MakeHost) -> None:
    line = "{{include shared/none.md}}\n"
    host = make({"one/SKILL.md": SKILL + line, "doc.md": line, "rule.md": " " + line})
    with pytest.raises(AssertionError) as exc:
        assert_includes_resolve(host)
    message = str(exc.value)
    for where in ("one/SKILL.md:6", "doc.md:1", "rule.md:1"):
        assert f"  {where}:" in message
    assert "agent.md" not in message


def test_assert_includes_resolve_passes_a_sound_host(make: MakeHost) -> None:
    assert_includes_resolve(
        make({"doc.md": "{{include shared/step.md}}\n", "shared/step.md": STEP})
    )
    for host in (EXAMPLE, MULTI, SOLO):
        assert_includes_resolve(host)


def test_a_command_in_a_fragment_is_checked_once(make: MakeHost) -> None:
    # The fence is the including body's, so the fragment is read in place.
    fenced = "```bash\n{{include shared/step.md}}\n```\n"
    host = make(
        {
            "one/SKILL.md": SKILL + fenced,
            "doc.md": fenced,
            "shared/step.md": "{cli} nonexistent\n",
        }
    )
    (command,) = prompt_commands(host)
    assert (command.source, command.line) == ("shared/step.md", 1)
    with pytest.raises(AssertionError, match=r"shared/step\.md:1: \{cli\} nonexistent"):
        assert_prompt_commands(host, typer_app(host))


def test_the_command_scan_leaves_a_broken_include_to_its_own_check(
    make: MakeHost,
) -> None:
    host = make({"doc.md": "{{include shared/none.md}}\n`{cli} install`\n"})
    assert [cmd.line for cmd in prompt_commands(host)] == [2]


@pytest.mark.parametrize("path", ["../outside.md", "meta.md", "nested.md"])
def test_the_command_scan_reads_only_what_the_renderer_includes(
    path: str, make: MakeHost, prompts: Path
) -> None:
    host = make(
        {
            "doc.md": f"{{{{include {path}}}}}\n",
            "meta.md": "---\nname: x\n---\n`{cli} nonexistent`\n",
            "nested.md": "{{include meta.md}}\n`{cli} nonexistent`\n",
        }
    )
    outside = prompts.parent / "outside.md"
    outside.write_text("`{cli} nonexistent`\n", encoding="utf-8")
    assert prompt_commands(host) == []


def test_the_command_scan_does_not_expand_frontmatter(make: MakeHost) -> None:
    rule = "---\nnote: |\n{{include shared/step.md}}\n---\nrule\n"
    host = make({"rule.md": rule, "shared/step.md": STEP})
    assert prompt_commands(host) == []


def test_a_fragment_that_is_also_a_doc_is_listed_once(make: MakeHost) -> None:
    host = make(
        {
            "one/SKILL.md": SKILL + "{{include doc.md}}\n",
            "doc.md": "`{cli} install`\n",
        }
    )
    assert [(cmd.source, cmd.line) for cmd in prompt_commands(host)] == [("doc.md", 1)]

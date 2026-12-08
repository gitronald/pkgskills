"""The host declaration: what a package ships and how its CLI is invoked.

A *host* is a package that bundles prompts as package data and exposes them
through its own CLI. It declares itself once, as a :class:`Host`, and mounts
the shared commands with :func:`pkgskills.cli.register`. Everything
``pkgskills`` renders, writes, or checks derives from that declaration plus the
installed package version, so nothing about the host is restated anywhere else.

Artifacts come in three kinds. A :class:`Skill` is materialized as a thin
*stub* that tells the model to print the real instructions with
``<cli> skill <name>``; a skill with several sources becomes a dispatcher whose
subcommands are the source names. A :class:`Rule` and an :class:`Agent`
are materialized as stamped *copies*, because the harness reads their full
text off disk with no model in the loop.

A :class:`Doc` is *not* an artifact: it is printed by ``<cli> doc <name>`` and
never written to disk. Docs live on :attr:`Host.docs` rather than in
:attr:`Host.artifacts`, since an artifact here is something materialized at a
location per mode and a doc has neither.

A :class:`Line` is not an artifact either: it is one line the host needs in a
file it does not own, such as a ``merge=union`` attribute for a generated
index. It is neither rendered from a prompt nor stamped, and it lives in the
repository whatever the install mode, so it sits on :attr:`Host.lines`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import metadata, resources
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

from pkgskills.harness import HARNESSES, Harness, Kind
from pkgskills.permissions import LEVELS, Level
from pkgskills.spec import SPEC, SpecError, Violation

if TYPE_CHECKING:
    from pathlib import Path

    from pkgskills.artifacts import InstallReport

Mode = Literal["global", "local"]
MODES: tuple[Mode, ...] = ("global", "local")

# Placeholder a prompt body may use for the host's own invocation. It is swapped
# for the mode-correct prefix at render time, only for artifacts that opt in.
CLI_TOKEN = "{cli}"


def source_name(source: str) -> str:
    """The name a prompt source contributes, from its path.

    A spec-conformant skill lives in its own directory as ``<name>/SKILL.md``,
    so the *directory* is what names it; every stem in that layout is the
    literal ``SKILL``. Any other file is named by its stem.
    """
    if SPEC.is_entry(source):
        return PurePosixPath(source).parent.name
    return PurePosixPath(source).stem


@dataclass(frozen=True)
class Skill:
    """A skill the host ships, installed as a print-on-demand stub.

    ``sources`` are resource paths under the host's prompt package. One source
    makes a plain skill whose frontmatter is lifted verbatim into the stub.
    Several sources make a dispatcher: the stub lists each source's name --
    its directory under the ``<name>/SKILL.md`` layout, its stem otherwise --
    as a subcommand and carries a generated (or ``description``-supplied)
    frontmatter of its own. ``render_cli`` substitutes ``{cli}`` in the bodies
    when they are printed; left unset it follows
    :attr:`Host.render_cli`.

    ``needs`` names the host's rules and agents this skill does not work
    without. An install or a check that names the skill covers them too; see
    :meth:`Host.select`. A bare install writes everything, so it matters only
    to a host with skills a person may install one at a time.
    """

    name: str
    sources: tuple[str, ...]
    description: str | None = None
    render_cli: bool | None = None
    previous_names: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()

    @property
    def kind(self) -> Kind:
        return Kind.SKILL

    @property
    def dispatches(self) -> bool:
        """True when the stub routes between several bodies."""
        return len(self.sources) > 1

    @property
    def subcommands(self) -> tuple[str, ...]:
        """The subcommand names, one per source, in declaration order."""
        return tuple(source_name(source) for source in self.sources)

    @property
    def body_names(self) -> tuple[str, ...]:
        """The names ``<cli> skill <name>`` accepts, one per source.

        A dispatcher's bodies are addressed by their source names, which are
        the subcommands the stub advertises. A single-source skill is addressed
        by the *skill's* name: that is what the model has — it is in the stub's
        frontmatter and in the slash command — and the source file need not be
        named after it.
        """
        return self.subcommands if self.dispatches else (self.name,)

    def source_for(self, subcommand: str) -> str:
        """The source behind ``subcommand``. Raises ``KeyError`` if unknown."""
        for source in self.sources:
            if source_name(source) == subcommand:
                return source
        raise KeyError(subcommand)


@dataclass(frozen=True)
class Rule:
    """A convention rule the host ships, installed as a stamped copy.

    ``previous_names`` lists the names this rule used to install under. A
    consumer that installed an earlier release still has the old file, still
    auto-loading and still stamped as this host's; ``install`` removes it when
    it carries the stamp and only reports it when it does not. The same field
    means the same thing on :class:`Skill` and :class:`Agent`.
    """

    name: str
    source: str
    render_cli: bool | None = None
    previous_names: tuple[str, ...] = ()

    @property
    def kind(self) -> Kind:
        return Kind.RULE


@dataclass(frozen=True)
class Agent:
    """A subagent definition the host ships, installed as a stamped copy."""

    name: str
    source: str
    render_cli: bool | None = None
    previous_names: tuple[str, ...] = ()

    @property
    def kind(self) -> Kind:
        return Kind.AGENT


@dataclass(frozen=True)
class Doc:
    """A reference document the host ships, printed and never installed.

    A skill body that defers detail to a sidecar file cannot reach that file
    once the body is printed from a package. Declaring the sidecar as a ``Doc``
    gives it a command — ``<cli> doc <name>`` — that renders it exactly the way
    ``skill`` renders a body, ``{cli}`` included.

    ``name`` may contain ``/`` so a host can namespace its docs by the skill
    that owns them (``tidy/fields``). That is a convention for the host to
    keep, not a rule: nothing here splits on the separator.

    ``skill`` names the host's skill whose body sends the reader here. The doc
    is then printed with the command prefix that skill's own stub uses, which
    matters only when the host's skills are not all installed in one place.
    Left unset, the doc prints as the host as a whole resolves.
    """

    name: str
    source: str
    render_cli: bool | None = None
    skill: str | None = None


@dataclass(frozen=True)
class Line:
    """One line the host needs in a repository file it does not own.

    The motivating case is ``<index path> merge=union`` in ``.gitattributes``,
    so a generated index resolves on merge instead of conflicting. ``path`` is
    repo-relative; ``key`` is the first whitespace-separated field, the token
    that identifies the line; ``value`` is the rest of it. ``install`` appends
    the line when no line names ``key``, rewrites one that names ``key`` with a
    different value only under ``--force``, and refuses to touch a file it
    cannot read. Whichever mode the install is in, the line goes in the
    repository: it is repo content, not tooling, so it has no home under
    ``$HOME``.

    Not stamped and not an artifact: nothing here renders from a prompt source,
    and a stamp has no place inside another tool's file.
    """

    path: str
    key: str
    value: str

    @property
    def text(self) -> str:
        """The line as written, whitespace-normalized, without its newline.

        Normalized the same way a line read back from the file is, so a value
        declared with padded or doubled spaces compares equal to its own
        install instead of reading as drift forever.
        """
        return " ".join((self.key, *self.value.split()))


Artifact = Skill | Rule | Agent

#: Anything that carries a prompt body and an opt-in ``{cli}`` substitution.
Declared = Artifact | Doc


@dataclass(frozen=True)
class ExtraCheck:
    """A host-specific row in the check table, over state ``pkgskills`` cannot see.

    Some of what a host must surface is per-clone, and a correct consumer may
    legitimately lack it — a registered pre-commit hook is the canonical case.
    A hook that never fires looks exactly like a hook that fires and finds
    nothing wrong, so it earns a line; failing the check over it would call a
    correctly installed consumer broken. Hence ``gates``, which lets a row
    report without gating.

    ``status`` is the host's own vocabulary, not :data:`pkgskills.artifacts.Status`.
    Two rules:

    * **Check the artifact, not a proxy for it.** Ask whether *this* host's
      thing is wired, not whether the mechanism that would run it exists — a
      hook runner present in the clone says nothing about whether the config
      names your hook.
    * **Keep "what an attempt did" and "what is" apart.** The status set for a
      write-time follow-up is not the status set for a read-only report;
      collapsing them into one overloaded vocabulary forces a caller to
      overpromise. That applies to anything :attr:`Host.after_install` reports
      too.

    ``gates`` is *this row's verdict*, not a standing policy: only the host
    knows which of its own statuses are failures, so it decides per row. A
    ``True`` row fails the check; a ``False`` row is reported and nothing more.
    ``note`` goes to stderr, for the sentence a one-word status cannot carry.
    """

    label: str
    status: str
    gates: bool
    note: str = ""


@dataclass(frozen=True)
class Host:
    """A package's declaration of its prompts and CLI.

    * ``dist`` is the distribution name, used to look up the installed version
      and to stamp generated files.
    * ``cli`` is the bare command name; in local mode it is prefixed with
      ``local_prefix`` (``uv run`` by default).
    * ``prompts`` is the dotted package that holds the prompt files.
    * ``artifacts`` lists what the host ships.
    * ``docs`` lists the reference documents it ships. They are printed by
      ``<cli> doc <name>`` and never installed, checked, or stamped, so they
      appear here rather than in ``artifacts``.
    * ``lines`` lists the single lines it needs in repository files it does
      not own. They are written and checked alongside the artifacts, in the
      repository whatever the mode, and never stamped.
    * ``render_cli`` is the default for every artifact and doc that leaves its
      own ``render_cli`` unset. A host whose every body uses ``{cli}`` sets it
      once here instead of repeating the flag on each declaration.
    * ``harnesses`` are the target tools, in declared order. Each artifact
      installs in every harness that supports its kind.
    * ``modes`` are the install modes this host supports, in preference order;
      the first is what the CLI uses when given no mode flag. A host whose
      skills only mean anything inside one repository declares
      ``modes=("local",)``, and the other mode stops being reachable at all —
      including by the stray ``install`` that would otherwise write stubs under
      ``$HOME`` and shadow the per-repo ones.
    * ``version`` overrides the metadata lookup; leave it unset in real hosts.
    * ``after_install`` runs once an install has written every artifact, for
      host-specific follow-up such as wiring a pre-commit hook. Its report
      carries ``force``, the user's consent to overwrite: a hook that edits a
      file in place honors it before replacing a line it did not write, while
      a hook that only creates files may ignore it.
    * ``extra_checks`` is its symmetric counterpart on the read side: called
      with ``(host, root, mode)`` during ``install --check``, it returns the
      rows for state ``pkgskills`` cannot derive, so a host with extra state keeps
      the shared table instead of writing its own ``install`` command.
    * ``permissions`` maps each :class:`~pkgskills.permissions.Level` to the Bash
      allow-rules that level *adds* over the one below it; declaring any of
      them mounts the ``permissions`` command. See :mod:`pkgskills.permissions` for
      what the ladder's rungs mean.
    * ``legacy_stamps`` describes the stamp lines the host wrote before it
      adopted ``pkgskills``. Each pattern has to match a whole line and capture
      the recorded mode, ``global`` or ``local``, as a named group ``mode``. A
      file with such a line counts as generated: it reads ``drifted``, a bare
      ``install`` overwrites it, edits included, and it is deleted as a stale
      local copy or at a previous name. So declare a pattern only for a stamp
      that also told readers not to edit the file, and match that stamp exactly,
      with any version token as ``\\S+``: a loose pattern hands ``install`` a
      hand-written file. A pattern cannot claim a stamp ``pkgskills`` wrote: the
      HTML comment of earlier releases is already recognized, and the current
      stamp is frontmatter. A host can drop a pattern once no supported upgrade
      starts from a release that wrote it; ``pkgskills`` cannot tell when.
    """

    dist: str
    cli: str
    prompts: str
    artifacts: tuple[Artifact, ...] = field(default_factory=tuple)
    docs: tuple[Doc, ...] = field(default_factory=tuple)
    lines: tuple[Line, ...] = field(default_factory=tuple)
    render_cli: bool = False
    modes: tuple[Mode, ...] = MODES
    local_prefix: str = "uv run"
    harnesses: tuple[Harness, ...] = HARNESSES
    version: str | None = None
    after_install: Callable[[InstallReport], None] | None = None
    extra_checks: Callable[[Host, Path, Mode | None], Sequence[ExtraCheck]] | None = (
        None
    )
    permissions: Mapping[Level, tuple[str, ...]] = field(
        default_factory=lambda: MappingProxyType(dict[Level, tuple[str, ...]]())
    )
    legacy_stamps: tuple[re.Pattern[str], ...] = ()

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Reject a declaration the rest of the package cannot serve."""
        if not self.dist or not self.cli or not self.prompts:
            raise ValueError("Host needs a dist, a cli, and a prompts package")
        if not self.modes:
            raise ValueError("Host must support at least one install mode")
        for mode in self.modes:
            if mode not in MODES:
                raise ValueError(
                    f"unknown install mode {mode!r}; choose from: " + ", ".join(MODES)
                )
        if len(set(self.modes)) != len(self.modes):
            raise ValueError("Host declares an install mode twice")
        if not self.harnesses:
            raise ValueError("Host must support at least one harness")
        if len({h.name for h in self.harnesses}) != len(self.harnesses):
            raise ValueError("Host declares duplicate harness names")
        seen: set[tuple[Kind, str]] = set()
        for art in self.artifacts:
            if not self.harnesses_for(art.kind):
                harness_names = ", ".join(h.name for h in self.harnesses)
                raise ValueError(
                    f"harnesses {harness_names!r} cannot install "
                    f"{art.kind.value} {art.name!r}"
                )
            key = (art.kind, art.name)
            if key in seen:
                raise ValueError(f"duplicate {art.kind.value} {art.name!r}")
            seen.add(key)
            for previous in art.previous_names:
                if not previous or previous == art.name:
                    raise ValueError(
                        f"{art.kind.value} {art.name!r} lists {previous!r} "
                        "as a previous name"
                    )
            if isinstance(art, Skill):
                if not art.sources:
                    raise ValueError(f"skill {art.name!r} declares no sources")
                subs = art.subcommands
                if len(set(subs)) != len(subs):
                    raise ValueError(
                        f"skill {art.name!r} has sources with duplicate names"
                    )
        # A previous name that another artifact of the kind still installs
        # under would have install remove the file it had just written.
        for art in self.artifacts:
            for previous in art.previous_names:
                if (art.kind, previous) in seen:
                    raise ValueError(
                        f"{art.kind.value} {art.name!r} lists {previous!r} as a "
                        f"previous name, but a {art.kind.value} still installs "
                        "under it"
                    )
        seen_lines: set[tuple[str, str]] = set()
        for line in self.lines:
            # `..` is refused as well as an absolute path: the line is written
            # under the repository root, and a path that climbs out of it
            # would edit a file the install never claimed to touch.
            parts = PurePosixPath(line.path).parts
            if not line.path or PurePosixPath(line.path).is_absolute() or ".." in parts:
                raise ValueError(f"line {line.key!r}: path must be repo-relative")
            # Padding or a leading `#` would write a line the reader never
            # matches to this key, so every install would append it again.
            if line.key.split() != [line.key] or line.key.startswith("#"):
                raise ValueError(
                    f"line in {line.path!r}: key must be one whitespace-free "
                    "token that does not start with '#'"
                )
            if not line.value.strip():
                raise ValueError(f"line {line.key!r} in {line.path!r} has no value")
            if (line.path, line.key) in seen_lines:
                raise ValueError(f"duplicate line {line.key!r} in {line.path!r}")
            seen_lines.add((line.path, line.key))
        # Raises when two bodies would answer to the same `skill <name>`.
        self.skill_sources()
        # Every skill name at once, so an author fixing several sees them all.
        # Only the names: reading and parsing every source here would put a
        # file walk on the import of any package that declares a host, and the
        # file-level rules are what `check_spec` and the harness's own loader
        # are for.
        named = [
            v
            for skill in self.skills
            for v in SPEC.check_declared_name(skill.name, where=f"skill {skill.name!r}")
        ]
        if named:
            raise SpecError(
                named,
                header=f"host {self.dist!r} declares skill names the spec rejects",
            )
        seen_docs: set[str] = set()
        for doc in self.docs:
            if doc.name in seen_docs:
                raise ValueError(f"duplicate doc {doc.name!r}")
            seen_docs.add(doc.name)
            # Docs are the one declared thing nothing else ever touches: they
            # are never installed and never checked, so a typo in `source`
            # would surface only when a model ran the command and got a
            # traceback. An artifact's source is exercised by the first
            # install; a doc's is exercised here or nowhere.
            if not self.has_source(doc.source):
                raise ValueError(
                    f"doc {doc.name!r}: no such prompt {doc.source!r} in {self.prompts}"
                )
            if doc.skill is not None and doc.skill not in {
                skill.name for skill in self.skills
            }:
                raise ValueError(
                    f"doc {doc.name!r}: no skill named {doc.skill!r} on this host"
                )
        needable = [art.name for art in self.artifacts if not isinstance(art, Skill)]
        for skill in self.skills:
            for need in skill.needs:
                if need not in needable:
                    raise ValueError(
                        f"skill {skill.name!r} needs {need!r}, which is not a "
                        "rule or agent this host declares"
                    )
                # A need is a bare name, so it cannot say which of two it means.
                if needable.count(need) > 1:
                    raise ValueError(
                        f"skill {skill.name!r} needs {need!r}, which names more "
                        "than one rule or agent of this host"
                    )
        for level in self.permissions:
            if level not in LEVELS:
                raise ValueError(f"unknown permission level {level!r}")
        # `none` is the rung that grants nothing; rules there would make the
        # ladder's floor a lie, since every higher level inherits it.
        if self.permissions.get(Level.none):
            raise ValueError("permission level 'none' must grant nothing")
        self._validate_legacy_stamps()

    def _validate_legacy_stamps(self) -> None:
        """Reject a legacy pattern that records no mode or takes in a pkgskills stamp.

        A pattern matches one line, so it is tried on the comment form, which would
        overlap the built-in entry, and on each line of the rendered map, bare and
        as a block map indents it.
        """
        if not self.legacy_stamps:
            return
        # Here rather than at the top of the module: stamp imports this module,
        # and only a host that declares a pattern needs a render at construction.
        from pkgskills.stamp import render_comment_stamp, render_stamp

        own: list[str] = []
        for mode in MODES:
            own.append(render_comment_stamp(self, mode))
            for line in render_stamp(self, mode).splitlines():
                own += [line, f"  {line}"]
        for pattern in self.legacy_stamps:
            if "mode" not in pattern.groupindex:
                raise ValueError(
                    f"legacy stamp {pattern.pattern!r} captures no group named 'mode'"
                )
            if any(pattern.fullmatch(line) for line in own):
                raise ValueError(
                    f"legacy stamp {pattern.pattern!r} matches pkgskills' own stamp"
                )

    # -- identity ----------------------------------------------------------

    def resolved_version(self) -> str:
        """The installed version of the host, or ``0.0.0`` when unknown.

        A missing distribution record (a source checkout that was never
        installed, say) must not make the stub unmanageable, so the fallback
        is a placeholder rather than an error.
        """
        if self.version is not None:
            return self.version
        try:
            return metadata.version(self.dist)
        except metadata.PackageNotFoundError:
            return "0.0.0"

    # -- modes -------------------------------------------------------------

    @property
    def default_mode(self) -> Mode:
        """The mode used when no mode flag is given, and the printing fallback.

        For a two-mode host this is the first it declares, ``global`` by default.
        For a single-mode host it is that mode, so the flag a host with one mode
        has no use for is never required.
        """
        return self.modes[0]

    def supports_mode(self, mode: Mode) -> bool:
        """True when ``mode`` is one this host installs in."""
        return mode in self.modes

    def invocation(self, mode: Mode) -> str:
        """The command prefix generated text uses to call this host's CLI."""
        return self.cli if mode == "global" else f"{self.local_prefix} {self.cli}"

    def install_command(
        self,
        mode: Mode,
        *,
        force: bool = False,
        names: Sequence[str] = (),
        check: bool = False,
    ) -> str:
        """The mode-correct ``install`` command, the one the stamp names.

        ``names`` are the skills the command is narrowed to. They follow the
        subcommand and come before every option: ``<cli> install NAME --local``.
        """
        parts = [self.invocation(mode), "install", *names, *self._mode_flag(mode)]
        if check:
            parts.append("--check")
        if force:
            parts.append("--force")
        return " ".join(parts)

    def check_command(self, mode: Mode, *, names: Sequence[str] = ()) -> str:
        """The mode-correct ``install --check`` command."""
        return self.install_command(mode, names=names, check=True)

    def uninstall_command(self, mode: Mode, *, names: Sequence[str] = ()) -> str:
        """The mode-correct ``uninstall`` command, without the ``--yes`` it needs.

        Printed for a person to read and then run, so the confirmation is left
        for them to add. ``names`` come before the options, as in
        :meth:`install_command`.
        """
        return " ".join(
            [self.invocation(mode), "uninstall", *names, *self._mode_flag(mode)]
        )

    def _mode_flag(self, mode: Mode) -> tuple[str, ...]:
        """The location flag a command for ``mode`` carries.

        ``--local`` always, and ``--global`` unless global is the host's
        default, where the bare command already means it.
        """
        if mode == "local":
            return ("--local",)
        return () if self.default_mode == "global" else ("--global",)

    def skill_command(self, mode: Mode, subcommand: str | None = None) -> str:
        """The command that prints a skill body for ``mode``."""
        cmd = f"{self.invocation(mode)} skill"
        return f"{cmd} {subcommand}" if subcommand else cmd

    def doc_command(self, mode: Mode, name: str | None = None) -> str:
        """The command that prints a reference document for ``mode``."""
        cmd = f"{self.invocation(mode)} doc"
        return f"{cmd} {name}" if name else cmd

    # -- prompts -----------------------------------------------------------

    def read(self, source: str) -> str:
        """The text of a bundled prompt, by its path under ``prompts``."""
        return (
            resources.files(self.prompts).joinpath(source).read_text(encoding="utf-8")
        )

    def has_source(self, source: str) -> bool:
        """True when ``source`` names a file inside the ``prompts`` package."""
        return resources.files(self.prompts).joinpath(source).is_file()

    def check_spec(self) -> list[Violation]:
        """Every way this host's skills depart from the Agent Skills spec.

        Also any rule or agent source the provenance stamp cannot join. Reads each
        source, so it is a deliberate call rather than something
        :meth:`validate` does on import. A host's own test suite is where this
        belongs — see :func:`pkgskills.testing.assert_spec_conformant`.
        """
        return SPEC.check_host(self)

    def renders_cli(self, art: Declared) -> bool:
        """Whether ``art``'s body gets ``{cli}`` substituted.

        The declaration decides when it says so; otherwise the host's own
        :attr:`render_cli` does, so a host whose every body uses the token
        declares it once.
        """
        return self.render_cli if art.render_cli is None else art.render_cli

    # -- artifact lookup ---------------------------------------------------

    def harnesses_for(self, kind: Kind) -> tuple[Harness, ...]:
        """The harnesses that support ``kind``, in declared order."""
        return tuple(h for h in self.harnesses if h.supports(kind))

    def select(self, names: Sequence[str] = ()) -> tuple[Artifact, ...]:
        """The artifacts an install or check narrowed to ``names`` covers.

        No names means every artifact. Otherwise each name is a skill's, and
        the selection is those skills with the rules and agents they declare
        in :attr:`Skill.needs`, in declared order. A subset is of skills,
        never of a dispatcher's sources. Raises ``ValueError`` naming the
        host's skills when a name is not one of them.
        """
        if not names:
            return self.artifacts
        known = {skill.name: skill for skill in self.skills}
        unknown = [name for name in names if name not in known]
        if unknown:
            raise ValueError(
                f"{self.dist} has no skill named {', '.join(map(repr, unknown))}; "
                f"its skills: {', '.join(known) or 'none'}"
            )
        needed = {need for name in names for need in known[name].needs}
        return tuple(
            art
            for art in self.artifacts
            if (art.name in needed and not isinstance(art, Skill))
            or (art.name in names and isinstance(art, Skill))
        )

    def placements(
        self, names: Sequence[str] = ()
    ) -> tuple[tuple[Artifact, Harness], ...]:
        """Supported pairs in artifact order, then declared harness order.

        ``names`` narrows the artifacts as :meth:`select` does.
        """
        return tuple(
            (art, harness)
            for art in self.select(names)
            for harness in self.harnesses_for(art.kind)
        )

    def of_kind(self, kind: Kind) -> tuple[Artifact, ...]:
        return tuple(art for art in self.artifacts if art.kind is kind)

    @property
    def skills(self) -> tuple[Skill, ...]:
        return tuple(art for art in self.artifacts if isinstance(art, Skill))

    @property
    def rules(self) -> tuple[Rule, ...]:
        return tuple(art for art in self.artifacts if isinstance(art, Rule))

    @property
    def agents(self) -> tuple[Agent, ...]:
        return tuple(art for art in self.artifacts if isinstance(art, Agent))

    def artifact(self, kind: Kind, name: str) -> Artifact:
        """The declared artifact of ``kind`` named ``name``."""
        for art in self.artifacts:
            if art.kind is kind and art.name == name:
                return art
        raise KeyError(f"{kind.value} {name!r}")

    def doc(self, name: str) -> Doc:
        """The declared doc named ``name``. Raises ``KeyError`` if unknown."""
        for doc in self.docs:
            if doc.name == name:
                return doc
        raise KeyError(f"doc {name!r}")

    def skill_sources(self) -> dict[str, tuple[Skill, str]]:
        """Every skill body by the name ``skill`` prints it under.

        Two namespaces share this mapping: a dispatcher contributes its source
        names, a single-source skill contributes its own name. A name claimed
        twice — by either namespace — is ambiguous and is rejected here rather
        than silently resolved to one of them. :meth:`validate` calls this, so
        a colliding host fails at construction, not at print time.
        """
        out: dict[str, tuple[Skill, str]] = {}
        for skill in self.skills:
            for name, source in zip(skill.body_names, skill.sources, strict=True):
                if name in out:
                    raise ValueError(
                        f"skill body {name!r} is declared by more than one skill"
                    )
                out[name] = (skill, source)
        return out


def names(artifacts: Iterable[Artifact]) -> list[str]:
    """The names of ``artifacts``, in order."""
    return [art.name for art in artifacts]

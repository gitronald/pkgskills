"""The shared command grammar, mounted onto a host's own typer app.

A host calls :func:`register` once and gains ``skill``, ``install``,
``uninstall``, and, when it declares them, ``doc``, ``rule``, ``agent``, and
``permissions``. Hosts with extra needs write their own commands on top of
:mod:`pkgskills.artifacts`; the grammar here is the part that should read the
same across every tool.

The ``pkgskills`` console script is the cross-host view: it discovers installed
hosts through the ``pkgskills.hosts`` entry-point group and checks them all.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import typer

from pkgskills import artifacts as install_mod
from pkgskills import permissions as perms
from pkgskills import project
from pkgskills.harness import Kind
from pkgskills.host import Agent, Artifact, Host, Mode, Rule
from pkgskills.rendering import doc_body, render_copy, skill_body
from pkgskills.spec import SpecError
from pkgskills.stamp import pkgskills_version

ENTRY_POINT_GROUP = "pkgskills.hosts"


def _err(message: str) -> None:
    typer.echo(message, err=True)


def _print_prompt(render: Callable[[], str]) -> None:
    """Print a prompt body, degrading rather than crashing on a narrow stdout.

    Bodies use characters beyond legacy console code pages. A traceback here
    would zero out the stub's only delivery path, so undecodable characters
    are escaped instead. A body that cannot be rendered, as when it includes a
    fragment that is not there, prints only the reason.
    """
    try:
        text = render()
    except SpecError as exc:
        _err(str(exc))
        raise typer.Exit(1) from None
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="backslashreplace")
    typer.echo(text, nl=False)


def _printing_mode(host: Host, art: Artifact | None = None) -> Mode:
    root = install_mod.find_repo_root(harnesses=host.harnesses)
    return install_mod.printing_mode(host, root, art)


def _skill_command(app: typer.Typer, host: Host) -> None:
    def skill(
        name: str | None = typer.Argument(
            None,
            help="Skill body to print; omit to print the only one, or to list them.",
        ),
        list_: bool = typer.Option(False, "--list", help="List the skill bodies."),
    ) -> None:
        """Print a bundled skill's instructions, or list them when given no name."""
        bodies = host.skill_sources()
        # A bare invocation on a dispatcher host lists: on a host shipping many
        # bodies it is the only thing the command can usefully mean, and it is
        # what the stub tells the model to run. `--list` stays the explicit form.
        if list_ or (name is None and len(bodies) > 1):
            for body in bodies:
                typer.echo(body)
            return
        if name is None:
            if not bodies:
                _err(f"{host.cli} ships no skill bodies")
                raise typer.Exit(1)
            name = next(iter(bodies))
        try:
            skill_, source = bodies[name]
        except KeyError:
            _err(f"unknown skill {name!r}; choose from: " + ", ".join(bodies))
            raise typer.Exit(1) from None
        mode = _printing_mode(host, skill_)
        _print_prompt(lambda: skill_body(host, skill_, source, mode))

    app.command("skill")(skill)


def _doc_command(app: typer.Typer, host: Host) -> None:
    def doc(
        name: str | None = typer.Argument(
            None, help="Document to print; omit when the host ships exactly one."
        ),
        list_: bool = typer.Option(False, "--list", help="List the documents."),
    ) -> None:
        """Print a bundled reference document."""
        docs = host.docs
        if list_:
            for declared in docs:
                typer.echo(declared.name)
            return
        if name is None:
            if len(docs) != 1:
                _err(
                    f"{host.cli} ships {len(docs)} docs; name one of: "
                    + ", ".join(d.name for d in docs)
                )
                raise typer.Exit(1)
            name = docs[0].name
        try:
            declared = host.doc(name)
        except KeyError:
            _err(
                f"unknown doc {name!r}; choose from: " + ", ".join(d.name for d in docs)
            )
            raise typer.Exit(1) from None
        owner = (
            host.artifact(Kind.SKILL, declared.skill)
            if declared.skill is not None
            else None
        )
        mode = _printing_mode(host, owner)
        _print_prompt(lambda: doc_body(host, declared, mode))

    app.command("doc")(doc)


def _copy_command(app: typer.Typer, host: Host, kind: Kind) -> None:
    arts = host.of_kind(kind)

    def show(
        name: str | None = typer.Argument(None, help=f"{kind.value} to print."),
        list_: bool = typer.Option(False, "--list", help=f"List the {kind.value}s."),
    ) -> None:
        if list_:
            for art in arts:
                typer.echo(art.name)
            return
        if name is None:
            if len(arts) != 1:
                _err(
                    f"{host.cli} ships {len(arts)} {kind.value}s; name one of: "
                    + ", ".join(a.name for a in arts)
                )
                raise typer.Exit(1)
            name = arts[0].name
        try:
            art = host.artifact(kind, name)
        except KeyError:
            _err(
                f"unknown {kind.value} {name!r}; choose from: "
                + ", ".join(a.name for a in arts)
            )
            raise typer.Exit(1) from None
        if not isinstance(art, Rule | Agent):  # pragma: no cover - kinds are copies
            raise typer.Exit(1)
        mode = _printing_mode(host, art)
        _print_prompt(lambda: render_copy(host, art, mode, stamp=False))

    show.__doc__ = f"Print a bundled {kind.value} definition."
    app.command(kind.value)(show)


#: What to do about a path that is another file's: the same words wherever a
#: check or an install says it. A name that differs only by case has no link.
_REMOVE_LINK = "remove the link if there is one"


def _relative(path: Path, root: Path) -> Path:
    try:
        return path.relative_to(root)
    except ValueError:
        return path


def _leftover_note(path: Path, root: Path) -> str:
    """The note for an unstamped file at a previous name; check and install share it."""
    return (
        f"note: {_relative(path, root)} sits at a name this host no longer "
        "installs under, but carries no stamp; remove it by hand if it is stale"
    )


def _unrequired_note(host: Host, root: Path, label: str) -> str | None:
    """What to say where the repository does not require the host, if it does not.

    A local stub calls the host through ``uv run``, which a clone can only
    answer from the repository's own environment. An install says it as a
    ``warning``, a check as a ``note`` that does not fail it: the files are as
    the host wrote them, and whether the host is installed some other way on
    every machine that matters is not something either can see.
    """
    reason = project.unrequired_reason(host, root)
    if reason is None:
        return None
    return (
        f"{label}: this repository does not require {host.dist} ({reason}), so "
        f"`{host.invocation('local')}` fails in a clone where {host.dist} is not "
        f"installed some other way; add {host.dist} to the repository's dependencies"
    )


def _repair_hints(
    host: Host,
    root: Path,
    mode: Mode | None,
    rows: list[install_mod.Check],
    lines: list[install_mod.LineCheck],
    names: Sequence[str] = (),
) -> list[str]:
    """The install commands that answer a failed check, one or two per mode.

    ``repair:`` is the plain command, which touches only what this host generated
    and appends missing lines, so it is safe to run as printed. ``overwrite:`` is
    the ``--force`` form. It names what it would replace, because a foreign file
    or a drifted line may be deliberate, and running it is a decision. A mode with
    a foreign file gets no ``repair:``, since a plain install there refuses.

    A stale row is answered by removal, not by an install that recreates it. A
    line is repaired by the install of whichever mode the repo is in, and an
    unreadable file by no install at all, which its row already says.

    ``names`` are the skills the check was narrowed to, and each command
    carries them, so a repair writes no more than the check judged.
    """
    pending = [row for row in rows if row.status != "stale"]
    fixable = [found for found in lines if found.status in ("missing", "drifted")]
    # Every install writes the lines, so --force in any mode rewrites a drifted
    # one, and every overwrite hint has to say so.
    drifted = [found.path for found in fixable if found.status == "drifted"]
    line_mode = mode or install_mod.printing_mode(host, root)
    modes = {row.mode for row in pending}
    if fixable:
        modes.add(line_mode)
    hints: list[str] = []
    for m in sorted(modes):
        rows_here = [row for row in pending if row.mode == m]
        # What an install would refuse with or without --force, as its guard
        # does: a directory where a file goes, or another artifact's file.
        blocked = {
            row.path: reason
            for row in rows_here
            if (
                reason := install_mod.blocked_reason(
                    host, row.artifact, m, root, row.harness
                )
            )
        }
        foreign = [
            row.path
            for row in rows_here
            if row.status == "foreign" and row.path not in blocked
        ]
        missing = m == line_mode and any(f.status == "missing" for f in fixable)
        # Only the names with a row to repair in this mode: a skill that is
        # healthy where it sits must not be installed a second time elsewhere.
        here = _names_behind(host, names, rows_here)
        for path, reason in blocked.items():
            # The install to run afterwards is the forced one when the mode
            # also holds a file that only --force replaces.
            after = host.install_command(m, force=bool(foreign), names=here)
            what = (
                f"remove the directory at {_relative(path, root)}"
                if path.is_dir()
                else f"{_relative(path, root)} is {reason}; {_REMOVE_LINK}"
            )
            hints.append(f"blocked: {what}, then run `{after}`")
        if not foreign and not blocked and (rows_here or missing):
            hints.append(f"repair: {host.install_command(m, names=here)}")
        if foreign or (m == line_mode and drifted):
            reach: list[str] = []
            if foreign:
                named = ", ".join(str(_relative(path, root)) for path in foreign)
                reach.append(f"replaces {named}")
            if drifted:
                named = ", ".join(
                    str(_relative(path, root)) for path in dict.fromkeys(drifted)
                )
                reach.append(f"rewrites a line in {named}")
            hints.append(
                f"overwrite: {host.install_command(m, force=True, names=here)}"
                f"  ({'; '.join(reach)})"
            )
    return hints


def _names_behind(
    host: Host, names: Sequence[str], rows: list[install_mod.Check]
) -> tuple[str, ...]:
    """The ``names`` whose selection holds one of ``rows``, in the order given."""
    touched = {(row.artifact.kind, row.artifact.name) for row in rows}
    return tuple(
        name
        for name in names
        if any((art.kind, art.name) in touched for art in host.select((name,)))
    )


def _named_check_note(host: Host, rows: list[install_mod.Check]) -> str | None:
    """The note for a full check that found some skills in the repository only.

    A repository may carry one skill of several on purpose, and a check with no
    name cannot tell that from a skill that went missing. So the check still
    fails, and this names the command that judges only the skills carried.

    Only a skill at its local path counts as carried. A global install that
    lacks a skill is out of date, which the repair line answers, and a file
    left at a previous name says nothing about the current one.
    """
    carried: list[str] = []
    known: list[str] = []
    for row in rows:
        if row.artifact.kind is not Kind.SKILL:
            continue
        name = row.artifact.name
        if name not in known:
            known.append(name)
        if row.mode == "local" and row.status not in ("missing", "stale"):
            if name not in carried:
                carried.append(name)
    present = {
        row.artifact.name
        for row in rows
        if row.artifact.kind is Kind.SKILL and row.status not in ("missing", "stale")
    }
    absent = [name for name in known if name not in present]
    if not carried or not absent:
        return None
    command = host.check_command("local", names=carried)
    return (
        f"note: {len(absent)} of {len(known)} skills are not installed; to check "
        f"only the ones this repository carries: `{command}`"
    )


def _carried_names(host: Host, root: Path) -> tuple[str, ...]:
    """The skills to judge where a named install left some of ``host``'s out.

    This command takes no names, so it reads the narrowing from the files. Where
    some location holds a copy a named install wrote, and some skill is at no
    location at all, the skills present are the ones judged, and the ones left
    out on purpose are not called missing.

    Empty, meaning everything, in every other case: no carried copy (which
    includes a repository whose only one was deleted), or every skill present
    somewhere. A narrowed check leaves out the lines, the host's own rows, and
    the rules no judged skill needs, so it is used only where a full one cannot
    pass.
    """
    modes = install_mod.location_modes(host, root)

    def paths(art: Artifact) -> list[Path]:
        return [
            install_mod.artifact_path(host, art, mode, root, harness)
            for mode in modes
            for harness in host.harnesses_for(art.kind)
        ]

    if not any(
        install_mod.is_carried(path, host)
        for art in host.artifacts
        for path in paths(art)
    ):
        return ()
    present = tuple(
        skill.name
        for skill in host.skills
        if any(install_mod.occupied(path) for path in paths(skill))
    )
    return () if len(present) == len(host.skills) else present


def run_check(
    host: Host, root: Path, mode: Mode | None, names: Sequence[str] = ()
) -> bool:
    """Print the drift table for ``host`` and return whether all rows are ok.

    The host's own :attr:`Host.extra_checks <pkgskills.host.Host.extra_checks>` rows
    print in the same table; only the ones that say they gate fold into the
    verdict.

    ``names`` narrows the table to those skills and what they need. The lines
    and the host's own rows are about the repository as a whole, and a narrowed
    install does not write them, so a narrowed check does not judge them.
    """
    typer.echo(
        f"{host.dist} {host.resolved_version()} via pkgskills {pkgskills_version()}, "
        f"harness {', '.join(h.name for h in host.harnesses)}"
    )
    try:
        rows = install_mod.check(host, root, mode, names=names)
    except SpecError as exc:
        _err(str(exc))
        return False
    for row in rows:
        line = f"{row.status:<8}{row.mode:<7}{_relative(row.path, root)}"
        if row.reason:
            line += f"  ({row.reason})"
        typer.echo(line)
    # The mode column is blank: a line lives in the repo whatever the mode.
    lines = [] if names else install_mod.check_lines(host, root)
    for found in lines:
        text = f"{found.status:<8}{'':<7}{_relative(found.path, root)}"
        if found.status == "drifted":
            text += f"  (gives `{found.found}`, not `{found.line.text}`)"
        elif found.status == "missing":
            text += f"  (no `{found.line.text}` line)"
        elif found.status == "unreadable":
            text += "  (cannot be read; fix the file, then reinstall)"
        typer.echo(text)
    extras = (
        tuple(host.extra_checks(host, root, mode))
        if host.extra_checks and not names
        else ()
    )
    for extra in extras:
        # The mode column is blank: these rows are about the clone, not about a
        # file that exists once per mode.
        typer.echo(f"{extra.status:<8}{'':<7}{extra.label}")
    for extra in extras:
        if extra.note:
            _err(f"note: {extra.note}")
    for path in install_mod.shadowed_skills(host, root, names=names):
        _err(
            f"note: a global copy shadows the per-repo stub at "
            f"{_relative(path, root)}; the global one is what loads"
        )
    for path in install_mod.doubled_carried(host, root, names=names):
        _err(
            f"note: a global copy loads beside the carried per-repo copy at "
            f"{_relative(path, root)}; both are in context on this machine"
        )
    # The same scope as the rows above: one mode when asked, else every mode.
    leftover = [
        path
        for m in (
            (mode,) if mode is not None else install_mod.location_modes(host, root)
        )
        for path in install_mod.leftover_previous(host, m, root, names=names)
    ]
    for path in leftover:
        _err(_leftover_note(path, root))
    # Only where a local copy is in place: a repository served by a global
    # install calls the host bare, and one with nothing installed has no stub.
    if any(
        row.mode == "local" and row.status not in ("missing", "stale") for row in rows
    ):
        unrequired = _unrequired_note(host, root, "note")
        if unrequired:
            _err(unrequired)
    bad = [row for row in rows if not row.ok]
    # A stale row is not repaired by rewriting the file — the file is the
    # problem. Point at the removal instead of the reinstall that recreates it.
    for row in bad:
        if row.status == "stale":
            _err(f"remove: {_relative(row.path, root)}")
    bad_lines = [found for found in lines if not found.ok]
    for hint in _repair_hints(host, root, mode, bad, bad_lines, names):
        _err(hint)
    note = None if names else _named_check_note(host, rows)
    if note:
        _err(note)
    others = install_mod.uncarried_skills(host, root, names) if names else []
    if others and mode != "global":
        _err(
            f"note: {len(others)} other skill{'s' if len(others) > 1 else ''} "
            f"({', '.join(others)}) installed here by a full install; to drop "
            f"what this repository does not carry: "
            f"`{host.uninstall_command('local', names=others)}`"
        )
    return not bad and not bad_lines and not any(extra.gates for extra in extras)


def run_install(
    host: Host, root: Path, mode: Mode, *, force: bool, names: Sequence[str] = ()
) -> None:
    """Install for ``mode`` and narrate the outcome, exiting 1 on refusal.

    ``names`` narrows the install to those skills and what they need.
    """
    if mode == "global" and shutil.which(host.cli) is None:
        # A host with no local mode cannot take the second suggestion.
        other = (
            "Install it as a tool, or re-run with --local."
            if host.supports_mode("local")
            else "Install it as a tool."
        )
        _err(
            f"warning: `{host.cli}` is not on PATH; a global stub dispatches via "
            f"bare `{host.cli}`. {other}"
        )
    try:
        report = install_mod.install(host, root, mode, force=force, names=names)
    except install_mod.ForeignArtifactError as exc:
        where = _relative(exc.path, root)
        if exc.forceable:
            _err(
                f"refusing to overwrite {where}: {exc.reason}. "
                "Re-run with --force to replace it."
            )
        else:
            # Removing a path that is another artifact's file removes that file.
            fix = "remove it" if exc.path.is_dir() else _REMOVE_LINK
            _err(
                f"cannot write {where}: {exc.reason}. --force does not "
                f"change that; {fix}, then install again."
            )
        raise typer.Exit(1) from None
    except SpecError as exc:
        _err(str(exc))
        raise typer.Exit(1) from None
    except OSError as exc:
        _err(f"cannot write: {exc}")
        raise typer.Exit(1) from None
    for path in report.written:
        typer.echo(f"wrote {_relative(path, root)}")
    for path in report.removed:
        typer.echo(f"removed stale local {_relative(path, root)}")
    for path in report.renamed:
        typer.echo(f"removed {_relative(path, root)} (a previous name)")
    for done in report.lines:
        where = _relative(done.check.path, root)
        if done.written:
            typer.echo(f"wrote `{done.check.line.text}` in {where}")
        elif done.check.status == "drifted":
            _err(
                f"note: {where} gives `{done.check.found}`, not "
                f"`{done.check.line.text}`; left alone as deliberate repo "
                "content. Re-run with --force to rewrite that line."
            )
        elif done.check.status == "unreadable":
            _err(
                f"note: {where} exists but cannot be read, so it was left "
                f"alone rather than overwritten; fix the file, then re-run."
            )
    for path in report.leftover:
        _err(_leftover_note(path, root))
    for path in report.shadowed:
        _err(
            f"note: a global copy shadows the per-repo stub at "
            f"{_relative(path, root)}; the global one is what loads here. "
            "Keep the stub if the repository carries it for clones with no "
            "global install; remove it otherwise"
        )
    if mode == "local":
        unrequired = _unrequired_note(host, root, "warning")
        if unrequired:
            _err(unrequired)


def _requested_mode(host: Host, local: bool | None) -> Mode:
    """The mode a ``--local/--global`` flag asks for, or the host's default.

    A host with one mode needs no flag, so ``None`` resolves to it. Naming the
    *other* mode is an error rather than a silent redirect: a local-only host
    asked to install globally would otherwise scatter stubs under ``$HOME``
    that then shadow the per-repo ones, which is the whole reason a host
    restricts its modes.
    """
    if local is None:
        return host.default_mode
    mode: Mode = "local" if local else "global"
    if not host.supports_mode(mode):
        flag = "--local" if local else "--global"
        raise ValueError(
            f"{host.cli} installs in {' and '.join(host.modes)} mode only; drop {flag}"
        )
    return mode


def _install_command(app: typer.Typer, host: Host) -> None:
    one_mode = len(host.modes) == 1
    # Both halves name the host's own default, since which mode a bare
    # `install` means is the host's to declare, not always global.
    mode_help = (
        f"This host installs in {host.default_mode} mode only; the flag is optional."
        if one_mode
        else f"Install into the enclosing repo (--local) or ~ (--global);"
        f" defaults to {host.default_mode}."
    )

    def install(
        names: list[str] | None = typer.Argument(
            None,
            metavar="SKILL",
            help="Skills to install or check, with the rules and agents they "
            "need. Default: everything this host ships.",
        ),
        local: bool | None = typer.Option(None, "--local/--global", help=mode_help),
        check: bool = typer.Option(
            False, "--check", help="Report drift without writing; exit 1 unless ok."
        ),
        force: bool = typer.Option(
            False,
            "--force",
            help="Replace files this host did not generate, and rewrite drifted lines.",
        ),
    ) -> None:
        """Materialize the generated files the harness reads, or check them."""
        root = install_mod.find_repo_root(harnesses=host.harnesses)
        # A flagless check on a two-mode host judges every occupied location,
        # since the harness loads from both. With one mode, or with a flag, there
        # is one location to judge, and it has to be one that exists at this root.
        scoped = local is not None or one_mode
        # A name given twice is one name: the commands printed back carry each once.
        chosen = tuple(dict.fromkeys(names or ()))
        try:
            # An unknown name is refused here, before anything is written.
            host.select(chosen)
            mode = _requested_mode(host, local)
            if scoped or not check:
                install_mod.require_mode(host, root, mode)
        except ValueError as exc:
            _err(str(exc))
            raise typer.Exit(1) from None
        if check:
            ok = run_check(host, root, mode if scoped else None, chosen)
            raise typer.Exit(0 if ok else 1)
        run_install(host, root, mode, force=force, names=chosen)

    app.command("install")(install)


def run_uninstall(
    host: Host, root: Path, mode: Mode, *, yes: bool, names: Sequence[str] = ()
) -> None:
    """Uninstall for ``mode`` and narrate it, one path per line.

    Without ``yes`` nothing is removed: the same lines say what would be, and
    the exit is 1 when there is anything to do. A file the host did not
    generate is left and named, and does not fail the command, since leaving
    it is the outcome an uninstall owes its owner.
    """
    try:
        report = install_mod.uninstall(host, root, mode, names=names, dry_run=not yes)
    except SpecError as exc:
        _err(str(exc))
        raise typer.Exit(1) from None
    except OSError as exc:
        _err(f"cannot remove: {exc}")
        raise typer.Exit(1) from None
    for path in report.removed:
        where = _relative(path, root)
        typer.echo(f"removed {where}" if yes else f"would remove {where}")
    for path in report.carried:
        where = _relative(path, root)
        typer.echo(
            f"marked {where} as carried" if yes else f"would mark {where} as carried"
        )
    for path in report.kept:
        _err(
            f"note: kept {_relative(path, root)}; a skill still installed here needs it"
        )
    for path, reason in report.left:
        _err(f"note: left {_relative(path, root)}: {reason}")
    if not names:
        for found in install_mod.check_lines(host, root):
            if found.status in ("ok", "drifted"):
                _err(
                    f"note: left the `{found.line.key}` line in "
                    f"{_relative(found.path, root)}; remove it by hand if "
                    "nothing else relies on it"
                )
        if host.after_install is not None:
            _err(
                f"note: whatever `{host.cli} install` set up beyond the files "
                "above is left in place"
            )
    if not report.removed and not report.carried:
        typer.echo(f"nothing of {host.dist}'s to remove ({mode})")
        return
    if not yes:
        _err("nothing was changed; re-run with --yes to do it")
        raise typer.Exit(1)


def _uninstall_command(app: typer.Typer, host: Host) -> None:
    one_mode = len(host.modes) == 1
    mode_help = (
        f"This host installs in {host.default_mode} mode only; the flag is optional."
        if one_mode
        else f"Remove from the enclosing repo (--local) or ~ (--global);"
        f" defaults to {host.default_mode}."
    )

    def uninstall(
        names: list[str] | None = typer.Argument(
            None,
            metavar="SKILL",
            help="Skills to remove, with the rules and agents only they need. "
            "Default: everything this host installed.",
        ),
        local: bool | None = typer.Option(None, "--local/--global", help=mode_help),
        yes: bool = typer.Option(
            False,
            "--yes",
            "-y",
            help="Remove the files. Without it, list what would be removed and exit 1.",
        ),
    ) -> None:
        """Remove the generated files this host installed, and only those."""
        root = install_mod.find_repo_root(harnesses=host.harnesses)
        chosen = tuple(dict.fromkeys(names or ()))
        try:
            host.select(chosen)
            mode = _requested_mode(host, local)
            install_mod.require_mode(host, root, mode)
        except ValueError as exc:
            _err(str(exc))
            raise typer.Exit(1) from None
        run_uninstall(host, root, mode, yes=yes, names=chosen)

    app.command("uninstall")(uninstall)


def _read_settings(path: Path) -> dict[str, object]:
    """Load a settings.json object (empty dict if absent); exit on malformed JSON.

    A missing file is a fresh, empty settings object. A present file must parse
    as a JSON object — a syntax error or a top-level array is a hard error
    rather than a silent overwrite of whatever the user had there. Bytes that
    are not UTF-8 land in the same place: ``UnicodeDecodeError`` is a
    ``ValueError``, not an ``OSError``, so it has to be named to be caught.
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        _err(f"could not read {path}: {exc}")
        raise typer.Exit(1) from None
    if not isinstance(data, dict):
        _err(f"{path} is not a JSON object; refusing to overwrite it.")
        raise typer.Exit(1)
    return data


def _report_merge(result: perms.MergeResult) -> None:
    for rule in result.added:
        typer.echo(f"  + {rule}")
    for rule in result.already:
        typer.echo(f"  = {rule} (already allowed)")
    for rule, reason in result.skipped:
        _err(f"  ! {rule} skipped ({reason})")


def _permissions_command(app: typer.Typer, host: Host) -> None:
    def permissions(
        level: str = typer.Option(
            "assist",
            "--level",
            help="Automation level, lowest to highest: "
            + "|".join(perms.levels())
            + " (or 0-3).",
        ),
        local_: bool = typer.Option(
            True,
            "--local/--global",
            help="Target the repo's .claude/settings.local.json (default) or the "
            "user-wide ~/.claude/settings.json.",
        ),
        apply: bool = typer.Option(
            False,
            "--apply",
            help="Merge the rules into settings.json (default: print them only).",
        ),
        codex: bool = typer.Option(
            False, "--codex", help="Print a Codex execution-policy rules fragment."
        ),
    ) -> None:
        """Print or apply an automation-level permission profile.

        Higher levels pre-authorize more of what this tool's skills run, so
        fewer commands prompt. The default prints a paste-ready block; `--apply`
        merges it additively into settings.json, never downgrading an existing
        deny/ask rule. `--codex` prints execution-policy rules to paste by hand.
        """
        try:
            lvl = perms.parse_level(level)
        except ValueError:
            _err(
                f"unknown level: {level!r}; choose from "
                f"{', '.join(perms.levels())} (or 0-3)"
            )
            raise typer.Exit(1) from None

        mode: Mode = "local" if local_ else "global"
        rules = perms.rules_for(host, lvl, mode)

        if codex:
            target = (
                f".codex/rules/{host.cli}.rules (loads only for a trusted project)"
                if local_
                else "~/.codex/rules/default.rules"
            )
            if apply:
                _err(
                    f"Codex rules are print-only; drop --apply and paste the "
                    f"fragment into {target}."
                )
                raise typer.Exit(1)
            typer.echo(f"# automation level: {lvl.value} ({mode})")
            typer.echo(f"# target: {target}")
            typer.echo(perms.render_codex_rules(rules), nl=False)
            return

        root = install_mod.find_repo_root(harnesses=host.harnesses)
        path = perms.settings_path(root, mode)

        if not apply:
            typer.echo(f"# automation level: {lvl.value} ({mode})")
            typer.echo(f"# target: {_relative(path, root)}")
            if not rules:
                typer.echo("# no rules — everything falls to the classifier")
            typer.echo(perms.render_block(rules), nl=False)
            return

        # A local grant is meant to stay in one checkout. Written through a
        # link to the user-wide file it would apply to every repository.
        user_wide = perms.settings_path(root, "global")
        if mode == "local" and install_mod.same_file(path, user_wide):
            _err(
                f"{_relative(path, root)} is a link to the user-wide settings "
                f"file ({user_wide}); refusing to write a local grant there. "
                "Use --global to grant it for every repository."
            )
            raise typer.Exit(1)
        settings = _read_settings(path)
        existing = settings.get("permissions", {})
        if not isinstance(existing, dict):
            # Same posture as a non-object top level: refuse rather than
            # replace. Merging into `{}` here would drop whatever was there.
            _err(
                f"{path}: 'permissions' is not a JSON object; refusing to overwrite it."
            )
            raise typer.Exit(1)
        result = perms.merge_allow(existing, rules)

        if not result.added:
            # Nothing new to grant: leave the file untouched rather than create
            # or reformat it for a no-op write.
            typer.echo(f"no new rules to add at level {lvl.value} ({mode})")
            _report_merge(result)
            return

        settings["permissions"] = result.permissions
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        typer.echo(f"wrote {_relative(path, root)} (level {lvl.value}, {mode})")
        _report_merge(result)

    app.command("permissions")(permissions)


def register(app: typer.Typer, host: Host) -> None:
    """Add the shared commands for ``host`` to ``app``.

    These commands anchor to the repository root, not the working directory. A
    host's own commands on ``app`` do not inherit that, and nothing here can
    impose it: they should call
    ``find_repo_root(harnesses=host.harnesses)`` so both halves of the CLI agree
    from any subdirectory.
    """
    _skill_command(app, host)
    _install_command(app, host)
    _uninstall_command(app, host)
    if host.docs:
        _doc_command(app, host)
    if host.rules:
        _copy_command(app, host, Kind.RULE)
    if host.agents:
        _copy_command(app, host, Kind.AGENT)
    if host.permissions:
        _permissions_command(app, host)


def typer_app(host: Host) -> typer.Typer:
    """A standalone typer app carrying only the shared commands."""
    app = typer.Typer(help=host.dist)
    register(app, host)
    return app


# -- the cross-host `pkgskills` script -------------------------------------------


def discover() -> list[Host]:
    """Every host registered under the ``pkgskills.hosts`` entry-point group."""
    from importlib import metadata

    hosts: list[Host] = []
    for ep in metadata.entry_points(group=ENTRY_POINT_GROUP):
        obj = ep.load()
        if isinstance(obj, Host):
            hosts.append(obj)
    return hosts


NO_HOSTS = f"no hosts registered under the {ENTRY_POINT_GROUP} entry-point group"

pkgskills_app = typer.Typer(help="Cross-host view of installed prompt packages.")


def _version_callback(value: bool) -> None:
    """Print `pkgskills X.Y.Z` and exit, before anything else is read."""
    if value:
        typer.echo(f"pkgskills {pkgskills_version()}")
        raise typer.Exit()


@pkgskills_app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show the installed pkgskills version and exit.",
    ),
) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@pkgskills_app.command("hosts")
def _hosts() -> None:
    """List the hosts registered in this environment."""
    found = discover()
    if not found:
        typer.echo(NO_HOSTS)
        return
    for host in found:
        kinds = ", ".join(
            f"{len(host.of_kind(kind))} {kind.value}"
            for kind in Kind
            if host.of_kind(kind)
        )
        typer.echo(f"{host.dist} {host.resolved_version()}  ({kinds})")


@pkgskills_app.command("check")
def _check() -> None:
    """Run every registered host's drift check from the current repo."""
    found = discover()
    if not found:
        typer.echo(NO_HOSTS)
        raise typer.Exit(1)
    ok = True
    for host in found:
        root = install_mod.find_repo_root(harnesses=host.harnesses)
        # As the host's own check does: a host with one mode is judged in it,
        # so its `extra_checks` are asked for the same mode by both commands.
        mode = host.modes[0] if len(host.modes) == 1 else None
        ok = run_check(host, root, mode, _carried_names(host, root)) and ok
    raise typer.Exit(0 if ok else 1)

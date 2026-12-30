"""Materialize, locate, and drift-check generated artifacts.

Two install modes, both first-class:

* **global**: one copy under ``$HOME`` serves every repository; the host CLI
  is on ``PATH`` and invoked bare.
* **local**: the copy lives under the repository root and the CLI is invoked
  through ``uv run`` (or the host's ``local_prefix``).

A file's mode is the one its location implies. A copy rendered for one mode
and carried to the other location reads as drifted, because the commands
embedded in it are wrong where it sits.

Where the repository root is ``$HOME`` itself the two locations are one, and it
is the global one: see :func:`location_modes`.

Which of the two a given host uses is the host's to declare: everything here
walks :attr:`Host.modes <pkgskills.host.Host.modes>` rather than both, so a host that
supports one mode is never checked at, or written to, the other's location.

Every write is guarded. A path occupied by anything that is not a plain file
this host generated (a hand-written file, a symlink, a directory, another
package's stamp) is *foreign* and is never replaced without ``force``. The
guard runs for every artifact before the first write, so a refused rule never
leaves a half-installed skill behind.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pkgskills.harness import Harness, Kind
from pkgskills.host import Artifact, Host, Line, Mode, Skill
from pkgskills.rendering import render
from pkgskills.spec import SpecError, Violation
from pkgskills.stamp import (
    is_stamped,
    legacy_reason,
    mask_versions,
    stamped_by,
    stamped_mode,
    stamped_named,
)

Status = Literal["ok", "drifted", "stale", "missing", "foreign"]

#: The verdicts for a :class:`~pkgskills.host.Line`, a file edited in place.
#: ``unreadable`` is its own status because ``--force`` cannot fix it: the
#: installer refuses to rewrite a file whose other lines it cannot see, so
#: both ``foreign`` and ``missing`` would promise a remedy it will not perform.
LineStatus = Literal["ok", "drifted", "missing", "unreadable"]


def _from_root(path: Path, root: Path | None) -> Path:
    """``path`` as named from ``root`` when it is inside it, else in full."""
    if root is None:
        return path
    try:
        return path.relative_to(root)
    except ValueError:
        return path


class ForeignArtifactError(Exception):
    """A write was refused because the target is not ours to replace.

    The message names ``path`` from ``root`` when one is given, as a reason
    that names a second path does. ``path`` itself is kept as it was passed.
    """

    def __init__(
        self,
        path: Path,
        reason: str,
        *,
        forceable: bool = True,
        root: Path | None = None,
    ) -> None:
        super().__init__(f"{_from_root(path, root)}: {reason}")
        self.path = path
        self.reason = reason
        #: False when ``--force`` would not help: the target cannot be written
        #: as a file at all, or writing it would write another artifact's file.
        self.forceable = forceable


@dataclass(frozen=True)
class Check:
    """The drift verdict for one artifact at one location."""

    artifact: Artifact
    mode: Mode
    harness: Harness
    path: Path
    status: Status
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass(frozen=True)
class LineCheck:
    """The verdict for one declared line, with the line found in its place.

    ``found`` is the whitespace-normalized line that names the key when the
    status is ``drifted``, so a caller can say what the file grants instead of
    only that it differs.
    """

    line: Line
    path: Path
    status: LineStatus
    found: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass(frozen=True)
class LineWrite:
    """What an install did about one line: the verdict before, and whether it wrote."""

    check: LineCheck
    written: bool


@dataclass(frozen=True)
class InstallReport:
    """What an install did, for the CLI to narrate and hooks to act on.

    ``previous`` is the mode an existing install resolved to before this one
    wrote anything, or ``None`` on a first install. A hook that keeps repo
    content in step with the mode — a pre-commit entry, say — needs it to tell
    a genuine switch from a same-mode refresh, since afterwards the fresh
    files always read as the requested mode.

    ``force`` carries the user's explicit consent to overwrite through to
    :attr:`Host.after_install <pkgskills.host.Host.after_install>`. Every
    artifact write is wholesale, so the flag is already spent by the time a
    hook runs; it is passed on for a hook that edits a file in place, which
    otherwise has no way to tell a line it may replace from one it must leave
    alone. The declared :attr:`~pkgskills.host.Host.lines` honor it the same
    way, and ``lines`` records what happened to each.

    ``renamed`` lists the stamped files removed from an artifact's previous
    names; ``leftover`` lists the unstamped files found there and left alone.

    ``names`` are the skills the install was narrowed to, empty for a full one.
    A narrowed install writes no lines and runs no hook, so a hook never sees a
    report with names; they are here for a caller that narrates the report.
    """

    host: Host
    mode: Mode
    root: Path
    written: tuple[Path, ...] = field(default_factory=tuple)
    removed: tuple[Path, ...] = field(default_factory=tuple)
    shadowed: tuple[Path, ...] = field(default_factory=tuple)
    force: bool = False
    previous: Mode | None = None
    lines: tuple[LineWrite, ...] = field(default_factory=tuple)
    renamed: tuple[Path, ...] = field(default_factory=tuple)
    leftover: tuple[Path, ...] = field(default_factory=tuple)
    names: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class UninstallReport:
    """What an uninstall removed, or with ``dry_run`` would remove.

    ``removed`` are the generated files it deleted. ``left`` are the paths it
    would not delete, each with the reason: something the host did not
    generate, or a path that reaches a file being kept. ``kept`` are the rules
    and agents a removed skill needs that a skill still installed needs too.
    ``carried`` are the remaining files it marked as carried.

    ``names`` are the skills the uninstall was narrowed to, empty for a full
    one. ``dry_run`` says nothing on disk changed.
    """

    host: Host
    mode: Mode
    root: Path
    removed: tuple[Path, ...] = field(default_factory=tuple)
    left: tuple[tuple[Path, str], ...] = field(default_factory=tuple)
    kept: tuple[Path, ...] = field(default_factory=tuple)
    carried: tuple[Path, ...] = field(default_factory=tuple)
    names: tuple[str, ...] = field(default_factory=tuple)
    dry_run: bool = False


# -- locations ---------------------------------------------------------------


def global_base() -> Path:
    """The base of every global artifact: the user's home directory.

    A function rather than a constant so importing the package never resolves
    the home directory, which raises where none can be determined.
    """
    return Path.home()


def _resolved_home() -> Path | None:
    """The home directory with symlinks resolved, or ``None`` where there is none."""
    try:
        return global_base().resolve()
    except RuntimeError:
        return None


def find_repo_root(
    start: Path | None = None, harnesses: Sequence[Harness] = ()
) -> Path:
    """The nearest directory at or above ``start`` that looks like a repo root.

    A repo root holds ``.git`` or any harness's config directory. A local
    install must target the root the harness loads from, not whatever
    subdirectory the command ran in. Falls back to ``start`` itself.

    A harness directory in ``$HOME`` is not a marker: ``~/.claude`` and
    ``~/.codex`` are where a global install lives, so they say nothing about the
    directories under them. ``~/.git`` is one, so a dotfiles repository keeps its
    root.

    The result is not proof of a repository, since the fallback returns a
    directory outside any. A host command that must not write outside a
    repository looks for ``.git`` at the result and above it.

    Deliberately a filesystem walk, never a question put to git: an ambient
    ``GIT_DIR`` would otherwise name a repository the user is not looking at.
    :mod:`pkgskills.proc` keeps the same posture on the write side.
    """
    base = (start or Path.cwd()).resolve()
    home = _resolved_home()
    for candidate in (base, *base.parents):
        if (candidate / ".git").exists():
            return candidate
        if candidate != home and any(
            (candidate / h.config_dir).is_dir() for h in harnesses
        ):
            return candidate
    return base


def root_is_home(root: Path) -> bool:
    """True when ``root`` is the home directory, however either is spelled.

    Both sides are resolved: a root comes out of :func:`find_repo_root` resolved
    and :func:`global_base` does not, so comparing built paths would miss a home
    reached through a symlink and take one file for two.
    """
    return _resolved_home() == root.resolve()


def location_modes(host: Host, root: Path) -> tuple[Mode, ...]:
    """The modes that name a location of their own for ``host`` at ``root``.

    The host's declared modes, except where the root is ``$HOME`` and the host
    has a global mode. Local and global paths then name the same files, which
    serve every repository on the machine, so the one location counts as global.
    A local-only host keeps its mode: it has no global copy to overwrite, and the
    only location it has is the one it asked for.
    """
    if host.supports_mode("global") and root_is_home(root):
        return ("global",)
    return host.modes


def require_mode(host: Host, root: Path, mode: Mode) -> None:
    """Raise ``ValueError`` unless ``host`` can be installed in ``mode`` at ``root``."""
    if not host.supports_mode(mode):
        raise ValueError(
            f"{host.dist} does not install in {mode} mode; "
            f"it supports: {', '.join(host.modes)}"
        )
    if mode not in location_modes(host, root):
        raise ValueError(
            f"{root} is the home directory, where {host.dist}'s {mode} and global "
            f"paths are the same files; run `{host.install_command('global')}` here, "
            f"or use --{mode} inside a repository"
        )


def artifact_path(
    host: Host, art: Artifact, mode: Mode, root: Path, harness: Harness
) -> Path:
    """Where ``art`` lives for ``mode``: under ``$HOME`` or under ``root``."""
    base = global_base() if mode == "global" else root
    return base / harness.relative_path(art.kind, art.name)


def previous_paths(
    host: Host, art: Artifact, mode: Mode, root: Path, harness: Harness
) -> list[tuple[str, Path]]:
    """Where ``art`` used to live for ``mode``, one path per previous name."""
    base = global_base() if mode == "global" else root
    return [
        (name, base / harness.relative_path(art.kind, name))
        for name in art.previous_names
    ]


def line_path(line: Line, root: Path) -> Path:
    """Where ``line``'s file lives: always under ``root``, whatever the mode."""
    return root / line.path


def occupied(path: Path) -> bool:
    """True when something sits at ``path``, a dangling symlink included."""
    return path.is_symlink() or path.exists()


def same_file(one: Path, other: Path) -> bool:
    """True when both paths exist and name one file on disk.

    Two built paths can differ as text and still be one file: a directory above
    either may be a link to the other's, and a case-insensitive volume folds
    names that differ only by case. Every decision to remove or overwrite a
    file asks this first, since a comparison of the paths as written would take
    one file for two and delete the copy it meant to keep.
    """
    try:
        return one.samefile(other)
    except OSError:
        return False


def read_plain(path: Path, *, newline: str | None = None) -> str | None:
    """The text of a readable plain file, else ``None``. Never raises.

    ``newline`` is as for :func:`open`: ``""`` keeps the file's line endings.
    """
    if path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open(encoding="utf-8", newline=newline) as file:
            return file.read()
    except (OSError, UnicodeDecodeError):
        return None


def is_generated(path: Path, host: Host) -> bool:
    """True only for a plain file that ``host`` generated."""
    text = read_plain(path)
    return text is not None and is_stamped(text, host)


def _is_full(path: Path, host: Host) -> bool:
    """True for a file ``host`` generated in an install that was not narrowed."""
    return is_generated(path, host) and not is_carried(path, host)


def is_carried(path: Path, host: Host) -> bool:
    """True for a plain file a named install of ``host`` wrote.

    Such a file is one a repository carries on purpose, a skill of several or
    something that skill needs. The stamp says so, which is the only record
    there is: nothing else remembers how an install was narrowed.
    """
    text = read_plain(path)
    return text is not None and stamped_named(text, host)


# -- checking ----------------------------------------------------------------


def classify(path: Path, host: Host, expected: str, mode: Mode) -> tuple[Status, str]:
    """Judge what sits at ``path`` against ``expected``, the current render.

    A file that cannot be read (bad permissions, not UTF-8) folds into
    ``foreign``, and the CLI points at ``--force``. That is honest only because
    every write here is wholesale: ``--force`` genuinely fixes it.
    """
    if not occupied(path):
        return "missing", "not installed"
    if path.is_symlink():
        return "foreign", "a symlink, not a plain file"
    if path.is_dir():
        return "foreign", "a directory, not a file"
    text = read_plain(path)
    if text is None:
        return "foreign", "unreadable or not UTF-8"
    if not is_stamped(text, host):
        other = stamped_by(text)
        if other == host.dist:
            return (
                "foreign",
                f"a {host.dist} stamp pkgskills did not write; hand-edited, or "
                f"from a release before {host.dist} adopted pkgskills",
            )
        if other:
            return "foreign", f"generated by {other}, not {host.dist}"
        return "foreign", "no stamp; hand-written or from an older release"
    if mask_versions(text, host) == mask_versions(expected, host):
        return "ok", ""
    recorded = stamped_mode(text, host)
    if recorded is not None and recorded != mode:
        return "drifted", f"rendered for mode={recorded}, installed where mode={mode}"
    return "drifted", (
        legacy_reason(text, host) or "content differs from the current render"
    )


def check_artifact(
    host: Host,
    art: Artifact,
    mode: Mode,
    root: Path,
    harness: Harness,
    *,
    installed: Mode | None | Literal["auto"] = "auto",
) -> Check:
    """The drift verdict for ``art`` at its ``mode`` location.

    A copy is ``stale`` when a resolved global install has superseded it and the
    harness loads both — see :func:`stale_local`. Content correctness is not the
    question there; the file's continued existence is, so the verdict outranks
    both ``ok`` *and* ``drifted``. Rewriting a drifted leftover would only
    recreate the file the remedy asks the user to remove.

    ``installed`` is :func:`installed_mode`'s answer, which is one fact per
    check run rather than per row; :func:`check` computes it once and passes it
    down. The default re-derives it, so a lone call still works.
    """
    path = artifact_path(host, art, mode, root, harness)
    # A file is judged against the render its own stamp names, so a carried
    # stub is not drifted under a full check, nor a full one under a named check.
    carried = is_carried(path, host)
    status, reason = classify(path, host, render(host, art, mode, named=carried), mode)
    # A carried copy is kept on purpose, so a global one beside it does not make
    # it a leftover; :func:`doubled_carried` reports the pair.
    if (
        status in ("ok", "drifted")
        and not carried
        and stale_local(host, art, mode, root, harness, installed=installed)
    ):
        return Check(
            art,
            mode,
            harness,
            path,
            "stale",
            "superseded by the global copy but still loaded; remove it",
        )
    return Check(art, mode, harness, path, status, reason)


def check(
    host: Host, root: Path, mode: Mode | None = None, *, names: Sequence[str] = ()
) -> list[Check]:
    """Drift for every artifact, or for the ones ``names`` selects.

    ``names`` narrows the run as :meth:`Host.select <pkgskills.host.Host.select>`
    does, so a repository that carries one skill of several checks it by name
    and is not told the rest are missing. Raises ``ValueError`` for a name that
    is not one of the host's skills.

    With ``mode`` given, each artifact is judged at that one location. Without
    it, every occupied location the host supports is judged, in the host's
    declared mode order (global first by default), then harness order. Kinds
    loaded from both bases can leave a stale copy at either. For each harness,
    an artifact present at neither location reports ``missing`` once, against
    its default mode's path. Where :func:`location_modes` finds one location,
    each file is judged once.
    """
    # One fact for the whole run: which mode an existing install resolves to.
    # Re-deriving it per row would re-walk the filesystem for every artifact.
    installed = installed_mode(host, root)
    modes = (mode,) if mode is not None else location_modes(host, root)
    every = host.placements()
    results: list[Check] = []
    current = {
        m: [artifact_path(host, art, m, root, harness) for art, harness in every]
        for m in modes
    }
    for art in host.select(names):
        harnesses = host.harnesses_for(art.kind)
        # Where one harness's copy is missing, it is judged where another
        # harness holds its own, not at the host's first mode: the repair then
        # restores the copy beside the one that survived.
        held = [
            m
            for m in modes
            if any(occupied(artifact_path(host, art, m, root, h)) for h in harnesses)
        ]
        locations = {
            harness.name: _distinct(
                host,
                art,
                root,
                harness,
                [
                    m
                    for m in modes
                    if mode is not None
                    or occupied(artifact_path(host, art, m, root, harness))
                ]
                or held[:1]
                or [modes[0]],
            )
            for harness in harnesses
        }
        for m in modes:
            for harness in harnesses:
                if m in locations[harness.name]:
                    results.append(
                        check_artifact(host, art, m, root, harness, installed=installed)
                    )
        # A stamped file at a name the artifact no longer installs under is
        # still loaded by the harness, so it is real drift. Only a stamped one:
        # an unstamped file there is somebody else's and earns no row.
        for m in modes:
            for harness in harnesses:
                for name, path in previous_paths(host, art, m, root, harness):
                    # A previous name that reaches a current file is that file.
                    if is_generated(path, host) and not any(
                        same_file(path, live) for live in current[m]
                    ):
                        results.append(
                            Check(
                                art,
                                m,
                                harness,
                                path,
                                "stale",
                                f"installed under the previous name {name!r}; "
                                "remove it",
                            )
                        )
    return results


def _distinct(
    host: Host, art: Artifact, root: Path, harness: Harness, modes: list[Mode]
) -> list[Mode]:
    """``modes`` without the ones whose path is an earlier mode's file.

    A local path that reaches the global file through a link is not a second
    copy, so it earns no row of its own.
    """
    kept: list[Mode] = []
    for m in modes:
        path = artifact_path(host, art, m, root, harness)
        if not any(
            same_file(path, artifact_path(host, art, earlier, root, harness))
            for earlier in kept
        ):
            kept.append(m)
    return kept


def leftover_previous(
    host: Host, mode: Mode, root: Path, *, names: Sequence[str] = ()
) -> list[Path]:
    """Unstamped files sitting at an artifact's previous names for ``mode``.

    Never removed, since nothing says they are ours; surfaced so the user can
    decide. Only plain files count — a directory or symlink at an old skill
    path is not a leftover rule that will be auto-loaded.
    """
    found: list[Path] = []
    for art, harness in host.placements(names):
        for _, path in previous_paths(host, art, mode, root, harness):
            text = read_plain(path)
            if text is not None and not is_stamped(text, host):
                found.append(path)
    return found


# -- lines -------------------------------------------------------------------


def _find_line(text: str, key: str) -> tuple[int, str] | None:
    """The last line of ``text`` whose first field is ``key``, normalized.

    Returns ``(line number, whitespace-normalized line)``. Last rather than
    first because that is the one git obeys for attributes: a file carrying
    both ``merge=union`` and a later ``merge=ours`` for the same pattern is a
    repo running ``ours``, and reading the first match would call it ``ok``.
    Normalizing whitespace keeps a padded but equivalent line from reading as
    drift. Blank and ``#`` lines are skipped. Patterns are compared as written,
    so a differently spelled pattern for the same file reads as absent — the
    safe direction, since the line then appended is the last match and wins.
    """
    found: tuple[int, str] | None = None
    for number, raw in enumerate(text.splitlines()):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split()
        if fields[0] == key:
            found = (number, " ".join(fields))
    return found


def _line_ending(text: str) -> str:
    """The ending of ``text``'s last terminated line, or ``\\n`` when it has none."""
    lines = text.splitlines(keepends=True)
    for raw in reversed(lines):
        ending = raw[len(raw.rstrip("\r\n")) :]
        if ending:
            return ending
    return "\n"


def _read_line(line: Line, root: Path) -> tuple[LineCheck, str]:
    """The verdict for ``line`` and the text it was read from, in one read.

    The text is ``""`` when the file is absent or unreadable, so a caller
    that goes on to edit has the same bytes the verdict came from.
    """
    path = line_path(line, root)
    if not occupied(path):
        return LineCheck(line, path, "missing"), ""
    text = read_plain(path, newline="")
    if text is None:
        return LineCheck(line, path, "unreadable"), ""
    found = _find_line(text, line.key)
    if found is None:
        return LineCheck(line, path, "missing"), text
    number, normalized = found
    if normalized == line.text:
        return LineCheck(line, path, "ok"), text
    return LineCheck(line, path, "drifted", normalized), text


def check_line(line: Line, root: Path) -> LineCheck:
    """The :data:`LineStatus` verdict for ``line`` in ``root``."""
    return _read_line(line, root)[0]


def check_lines(host: Host, root: Path) -> list[LineCheck]:
    """The verdict for every line the host declares."""
    return [check_line(line, root) for line in host.lines]


def write_line(line: Line, root: Path, *, force: bool = False) -> LineWrite:
    """Put ``line`` in its file: append when absent, rewrite in place under ``force``.

    Other lines are preserved — the line is appended or one line amended,
    never the file rewritten from scratch. A line naming the key with another
    value is left alone unless ``force`` is set, since the file is repo
    content a user may have set deliberately. An unreadable file is left alone
    ``force`` or not: with no text in hand there is no edit that would not
    discard the rest of the file.
    """
    # One read: the edit below works on the very text the verdict came from.
    before, text = _read_line(line, root)
    if before.status in ("ok", "unreadable"):
        return LineWrite(before, False)
    path = before.path
    if before.status == "missing":
        # Absent, or a readable file with no line for the key: anything else
        # was called `unreadable` above.
        # The file's own line ending, kept: the text was read untranslated.
        eol = _line_ending(text)
        if text and not text.endswith(("\n", "\r")):
            text += eol
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + line.text + eol, encoding="utf-8", newline="")
        return LineWrite(before, True)
    if not force:
        return LineWrite(before, False)
    found = _find_line(text, line.key)
    assert found is not None  # `drifted` means this same text has the line
    number = found[0]
    lines = text.splitlines(keepends=True)
    ends = lines[number][len(lines[number].rstrip("\r\n")) :]
    lines[number] = line.text + ends
    path.write_text("".join(lines), encoding="utf-8", newline="")
    return LineWrite(before, True)


def write_lines(host: Host, root: Path, *, force: bool = False) -> list[LineWrite]:
    """:func:`write_line` for every line the host declares, in order."""
    return [write_line(line, root, force=force) for line in host.lines]


def installed_mode(host: Host, root: Path, art: Artifact | None = None) -> Mode | None:
    """The mode an existing install resolves to, or ``None``.

    With ``art``, the mode that artifact itself is installed in, when it is
    installed anywhere: a repository may carry one skill locally beside a
    global install of the rest, and what is printed for that skill has to use
    the prefix its own stub does. An artifact installed nowhere resolves as the
    host does.

    Modes are tried in the host's declared order, so the host's preference
    decides which of two coexisting installs is the one being used.

    Used to render printed bodies with the prefix the installed stub uses, so
    what the model reads agrees with the commands it was told to run. Skills
    decide it whenever the host ships any, because the stub is what carries
    those commands; a host that ships none falls back to its other artifacts so
    the answer stays grounded in what is actually on disk.

    ``None`` means *nothing is installed* and is deliberately not folded into a
    default here: callers that need a mode to print with substitute the host's
    :attr:`~pkgskills.host.Host.default_mode` themselves, while callers asking "has
    this repo been pinned to global?" need the difference.
    """
    groups: list[Sequence[Artifact]] = [host.skills or host.artifacts]
    if art is not None:
        groups.insert(0, (art,))
    for artifacts in groups:
        for mode in location_modes(host, root):
            for harness in host.harnesses:
                for found in artifacts:
                    # A file, reached through a link or not: a directory or a
                    # dangling link sits at the path and installs nothing.
                    if (
                        harness.supports(found.kind)
                        and artifact_path(host, found, mode, root, harness).is_file()
                    ):
                        return mode
    return None


def printing_mode(host: Host, root: Path, art: Artifact | None = None) -> Mode:
    """The mode a *printed* body should render ``{cli}`` for.

    ``art`` is the artifact being printed, as for :func:`installed_mode`.

    :func:`installed_mode` when anything is installed, the first mode with a
    location at ``root`` when nothing is, which is the host's
    :attr:`~pkgskills.host.Host.default_mode` everywhere but ``$HOME``. That is the
    whole of the "which prefix do I print?" decision, exported because a host that
    keeps a print command of its own has to make it the same way ``skill`` and
    ``doc`` do or the commands it prints will not run.
    """
    return installed_mode(host, root, art) or location_modes(host, root)[0]


def stale_local(
    host: Host,
    art: Artifact,
    mode: Mode,
    root: Path,
    harness: Harness,
    *,
    installed: Mode | None | Literal["auto"] = "auto",
) -> bool:
    """True when a local copy of ``art`` is live leftovers from before a switch.

    A resolved global install serves this repo, yet a per-repo copy of a kind
    the harness loads from *both* bases is still sitting there — so it is in
    context right now, matching content or not. The remedy is to remove it, not
    to regenerate it.

    Four guards keep the verdict honest:

    * Only ``local`` rows, and only for a host that has a global mode at all —
      a local-only host can have nothing supersede its per-repo copy. The
      asymmetry is deliberate: a *global* copy present during a local install
      is shared infrastructure serving every other repository, never this
      repo's leftover, and is never flagged.
    * Only a genuinely resolved global install counts, so a local-only copy in
      a repo with no global install still reads ``ok``.
    * Only when this harness's global path is occupied: another harness's copy
      cannot supersede this one.
    * Only when the root is not ``$HOME``, where the two paths name one file,
      not a leftover second one.

    ``installed`` lets a caller judging many artifacts hand in
    :func:`installed_mode`'s answer instead of paying for it once per row.
    """
    if mode != "local" or not harness.both_load(art.kind):
        return False
    if not host.supports_mode("global"):
        return False
    resolved = installed_mode(host, root) if installed == "auto" else installed
    if resolved != "global":
        return False
    glob = artifact_path(host, art, "global", root, harness)
    local = artifact_path(host, art, "local", root, harness)
    # The global copy has to be a file to supersede anything, and a different
    # file from the local one.
    return glob.is_file() and not root_is_home(root) and not same_file(local, glob)


def shadowed_skills(host: Host, root: Path, *, names: Sequence[str] = ()) -> list[Path]:
    """Local skill stubs that a global copy of the same skill shadows.

    Under Claude Code's precedence the global skill wins, so a per-repo stub
    with the same name is inert. Empty when the repo root is ``$HOME``, where
    the two paths coincide and there is really only one file, and empty for a
    host with no global mode, which never puts a stub there to shadow with.
    ``names`` narrows the skills looked at.
    """
    if not host.supports_mode("global") or root_is_home(root):
        return []
    out: list[Path] = []
    for skill in host.select(names):
        if not isinstance(skill, Skill):
            continue
        for harness in host.harnesses_for(skill.kind):
            if not harness.shadows(skill.kind):
                continue
            glob = artifact_path(host, skill, "global", root, harness)
            local = artifact_path(host, skill, "local", root, harness)
            if same_file(local, glob):
                continue
            if occupied(glob) and occupied(local):
                out.append(local)
    return out


def doubled_carried(host: Host, root: Path, *, names: Sequence[str] = ()) -> list[Path]:
    """Carried local copies that a global copy loads beside.

    Only kinds the harness loads from both bases: both copies are then in
    context at once. The local one was written by a named install, so it stays
    and is not ``stale``, and this is how a check says the pair exists. Empty at
    ``$HOME``, where the two paths are one file.
    """
    if not host.supports_mode("global") or root_is_home(root):
        return []
    out: list[Path] = []
    for art, harness in host.placements(names):
        if not harness.both_load(art.kind):
            continue
        local = artifact_path(host, art, "local", root, harness)
        glob = artifact_path(host, art, "global", root, harness)
        if is_carried(local, host) and occupied(glob) and not same_file(local, glob):
            out.append(local)
    return out


# -- writing -----------------------------------------------------------------


def _file_id(path: Path) -> tuple[int, int] | None:
    """What identifies the file ``path`` reaches, or ``None`` when none is there."""
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_dev, found.st_ino


def _reaches_reason(twin: Path, root: Path) -> str:
    """Why a path is not written or removed: it is ``twin``, another file's path.

    ``twin`` is named from ``root`` when it is inside it, as a repository's own
    paths are printed, and in full when it is not: the global copy.
    """
    return (
        f"the same file as {_from_root(twin, root)}, reached through a link or "
        "a name that differs only by case"
    )


def blocked_reason(
    host: Host, art: Artifact, mode: Mode, root: Path, harness: Harness
) -> str | None:
    """Why ``art`` cannot be written at its ``mode`` path, ``--force`` or not.

    ``None`` when it can. Two states block a write. A directory sits where the
    file goes. Or the path reaches, through a link above it, the file of a
    different artifact, so the write would replace that one.

    The same artifact's copy for another harness is not a different artifact:
    the two renders are the same bytes, so harness directories linked together
    are one file written twice. Nor is a link at the path itself, which a write
    replaces with a plain file and never follows.
    """
    path = artifact_path(host, art, mode, root, harness)
    if path.is_symlink():
        return None
    if path.is_dir():
        return "a directory, not a file"
    here = _file_id(path)
    if here is None:
        return None
    for other, other_harness in host.placements():
        if other is art:
            continue
        twin = artifact_path(host, other, mode, root, other_harness)
        if _file_id(twin) == here:
            return _reaches_reason(twin, root)
    return None


def guard(
    host: Host, root: Path, mode: Mode, *, force: bool, names: Sequence[str] = ()
) -> None:
    """Refuse the install if any target is foreign and ``force`` is off.

    Two states are refused with ``force`` on as well, since it cannot help: a
    directory where the file goes, and a target that is another artifact's file
    reached through a link. Both are checked for every target before the first
    write, so a forced install is never left half done by them.
    """
    for art, harness in host.placements(names):
        path = artifact_path(host, art, mode, root, harness)
        reason = blocked_reason(host, art, mode, root, harness)
        if reason is not None:
            raise ForeignArtifactError(path, reason, forceable=False, root=root)
    if force:
        return
    for art, harness in host.placements(names):
        path = artifact_path(host, art, mode, root, harness)
        if occupied(path) and not is_generated(path, host):
            status, reason = classify(path, host, "", mode)
            raise ForeignArtifactError(
                path, reason if status == "foreign" else "foreign", root=root
            )


def write_artifact(
    host: Host,
    art: Artifact,
    mode: Mode,
    root: Path,
    harness: Harness,
    *,
    named: bool = False,
) -> Path:
    """Write ``art``'s render for ``mode``, creating parents as needed.

    A symlink at the target, dangling or not, is replaced with a plain file
    rather than written through, so a write can never reach outside the tree
    it was aimed at. ``named`` writes the render of an install narrowed to named
    skills, whose stamp records it.
    """
    path = artifact_path(host, art, mode, root, harness)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        path.unlink()
    path.write_text(render(host, art, mode, named=named), encoding="utf-8")
    return path


def remove_stale_local(
    host: Host, root: Path, *, names: Sequence[str] = ()
) -> list[Path]:
    """Drop per-repo copies that a fresh global install supersedes.

    Only runs after a global install, never removes anything the host did not
    generate, and never touches a path that coincides with the global one.
    The reverse cleanup is deliberately absent: a local install never deletes
    the global copy that serves every other repository.

    Only a kind the harness loads from both bases is removed, the same line
    :func:`stale_local` draws, so removal agrees with the check. A local copy
    the global one shadows is inert, and may be a stub the repository carries
    on purpose for clones with no global install, so it stays. So does a copy
    of any kind whose stamp says a named install wrote it (:func:`is_carried`).
    """
    if root_is_home(root):
        return []
    removed: list[Path] = []
    for art, harness in host.placements(names):
        if not harness.both_load(art.kind):
            continue
        local = artifact_path(host, art, "local", root, harness)
        # Reached through a link, the local path is the global file itself.
        if same_file(local, artifact_path(host, art, "global", root, harness)):
            continue
        # A copy a named install wrote is one the repository carries.
        if is_generated(local, host) and not is_carried(local, host):
            local.unlink()
            removed.append(local)
    return removed


def _unlink(path: Path, *, with_dir: bool) -> None:
    """Delete the file at ``path``, and with ``with_dir`` its directory if empty.

    ``with_dir`` is for a skill's stub, whose directory goes with it when
    nothing else is in it. A directory that still holds something is left.
    """
    path.unlink()
    if with_dir:
        try:
            path.parent.rmdir()
        except OSError:
            pass


def remove_previous(
    host: Host, mode: Mode, root: Path, *, names: Sequence[str] = ()
) -> list[Path]:
    """Drop the stamped files at every artifact's previous names for ``mode``.

    The same test :func:`remove_stale_local` applies: only a plain file this
    host generated is removed, so a hand-written file at an old name — or
    another package's — is never touched. A skill's directory is removed with
    its stub when nothing else is in it; a directory that still holds
    something is left as it is.
    """
    removed: list[Path] = []
    current = [
        artifact_path(host, art, mode, root, harness)
        for art, harness in host.placements()
    ]
    for art, harness in host.placements(names):
        for _, path in previous_paths(host, art, mode, root, harness):
            # Guarded by validate for names that match as written. On disk a
            # previous name can still reach a current file, through a link or a
            # volume that ignores case, and that file was just written.
            if not is_generated(path, host) or any(
                same_file(path, live) for live in current
            ):
                continue
            _unlink(path, with_dir=art.kind is Kind.SKILL)
            removed.append(path)
    return removed


def require_renders(host: Host, artifacts: Iterable[Artifact], mode: Mode) -> None:
    """Raise ``SpecError`` naming everything that keeps ``artifacts`` from rendering.

    Called before the first write or removal, so a source that cannot be rendered
    stops the run with the tree as it was.
    """
    violations: list[Violation] = []
    for art in artifacts:
        try:
            render(host, art, mode)
        except SpecError as exc:
            violations.extend(exc.violations)
    if violations:
        raise SpecError(
            violations, header=f"{host.dist} has sources that cannot be rendered"
        )


def install(
    host: Host,
    root: Path,
    mode: Mode,
    *,
    force: bool = False,
    names: Sequence[str] = (),
) -> InstallReport:
    """Write every artifact for ``mode`` and run the host's follow-up hook.

    After the artifacts: the declared lines go into their files under
    ``root``, and the stamped files at any previous names are removed.

    ``names`` narrows the install to those skills and what they need, as
    :meth:`Host.select <pkgskills.host.Host.select>` does. Everything the
    install does is narrowed with it: the guard, the writes, and the removal of
    stale and renamed copies. The declared lines and the follow-up hook set a
    repository up for the host as a whole, so a narrowed install leaves them to
    a full one. A name that is not one of the host's skills raises
    ``ValueError`` before anything is written.

    Raises :class:`ForeignArtifactError` before writing anything when a target
    is not ours and ``force`` is off, and ``ValueError`` when ``mode`` is not
    one the host supports, or names a location that is really the global one —
    a local-only host must not be written under ``$HOME`` by a caller that
    bypassed the CLI's own check, and neither must a local stub replace the
    global one. Raises :class:`~pkgskills.spec.SpecError`, also before writing
    anything, when a source cannot be rendered.
    """
    require_mode(host, root, mode)
    names = tuple(names)
    placements = host.placements(names)
    guard(host, root, mode, force=force, names=names)
    require_renders(host, host.select(names), mode)
    # Resolved before the first write, since afterwards the fresh files always
    # read as the requested mode.
    previous = installed_mode(host, root)
    # A named install marks what it writes as carried, except a file a full
    # install already put there: repairing one stub of a full install by name
    # must not turn it into a copy a later global install leaves behind.
    written = tuple(
        write_artifact(
            host,
            art,
            mode,
            root,
            harness,
            named=bool(names)
            and not _is_full(artifact_path(host, art, mode, root, harness), host),
        )
        for art, harness in placements
    )
    removed: tuple[Path, ...] = ()
    shadowed: tuple[Path, ...] = ()
    if mode == "global":
        removed = tuple(remove_stale_local(host, root, names=names))
    else:
        shadowed = tuple(shadowed_skills(host, root, names=names))
    lines = () if names else tuple(write_lines(host, root, force=force))
    renamed = tuple(remove_previous(host, mode, root, names=names))
    leftover = tuple(leftover_previous(host, mode, root, names=names))
    report = InstallReport(
        host,
        mode,
        root,
        written,
        removed,
        shadowed,
        force,
        previous,
        lines,
        renamed,
        leftover,
        names,
    )
    if host.after_install is not None and not names:
        host.after_install(report)
    return report


# -- removing ----------------------------------------------------------------


def _installed_skills(host: Host, mode: Mode, root: Path) -> list[Skill]:
    """The host's skills with something at their ``mode`` path, in any harness.

    Occupied, not generated: a file the host did not write there still stands
    for the skill, and counting it keeps what it needs.
    """
    return [
        skill
        for skill in host.skills
        if any(
            occupied(artifact_path(host, skill, mode, root, harness))
            for harness in host.harnesses_for(skill.kind)
        )
    ]


def _remaining(
    host: Host, mode: Mode, root: Path, names: Sequence[str]
) -> tuple[Artifact, ...]:
    """What a named uninstall leaves on purpose: the other skills and their needs.

    The skills installed at ``mode`` that ``names`` does not name, with the
    rules and agents they need. Empty for a full uninstall.
    """
    if not names:
        return ()
    staying = [
        skill.name
        for skill in _installed_skills(host, mode, root)
        if skill.name not in names
    ]
    return host.select(staying) if staying else ()


def uninstall(
    host: Host,
    root: Path,
    mode: Mode,
    *,
    names: Sequence[str] = (),
    dry_run: bool = False,
) -> UninstallReport:
    """Remove the files ``host`` generated at its ``mode`` location.

    With no names, every artifact's file, and any stamped file at a previous
    name. With ``names``, those skills and the rules and agents they need,
    except a rule or agent that a skill still installed at the location needs
    as well. A name that is not one of the host's skills raises ``ValueError``
    before anything is removed.

    Only a plain file the host generated is deleted, the test
    :func:`remove_stale_local` and :func:`remove_previous` apply. Anything else
    at a path is left and reported. So is a path that reaches, through a link
    or a volume that ignores case, a file that is staying: another mode's copy,
    or the file of an artifact this run does not remove. A skill's directory
    goes with its stub when nothing else is in it.

    A named uninstall at the local location then marks what remains as carried:
    the skills still installed there and what they need are the ones the
    repository now carries, so their files get the stamp a named install
    writes. A file the host did not generate is not marked.

    The declared lines and whatever :attr:`Host.after_install
    <pkgskills.host.Host.after_install>` set up are not touched.

    ``dry_run`` reports what would happen and changes nothing. Raises
    ``ValueError`` when ``mode`` is not one the host has a location for at
    ``root``, as :func:`install` does. Raises :class:`~pkgskills.spec.SpecError`
    before removing anything, in a dry run too, when a file to be marked as
    carried cannot be rendered.
    """
    require_mode(host, root, mode)
    names = tuple(names)
    selected = host.select(names)
    remaining = _remaining(host, mode, root, names)
    if mode == "local":
        require_renders(host, remaining, mode)
    going = [art for art in selected if art not in remaining]
    kept = tuple(
        path
        for art in selected
        if art in remaining
        for harness in host.harnesses_for(art.kind)
        if occupied(path := artifact_path(host, art, mode, root, harness))
    )
    # Every file that has to survive: the other location's copies, and at this
    # one the files of every artifact that is not going.
    staying = [
        artifact_path(host, art, m, root, harness)
        for art, harness in host.placements()
        for m in location_modes(host, root)
        if m != mode or art not in going
    ]
    # Each path that may go, once and in order: an artifact's file, then its
    # previous names. The value says whether it is some artifact's current path.
    targets: dict[Path, bool] = {}
    skill_dirs: set[Path] = set()
    for art in going:
        for harness in host.harnesses_for(art.kind):
            here = artifact_path(host, art, mode, root, harness)
            olds = [old for _, old in previous_paths(host, art, mode, root, harness)]
            for path in (here, *olds):
                targets[path] = targets.get(path, False) or path == here
                if art.kind is Kind.SKILL:
                    skill_dirs.add(path.parent)
    removed: list[Path] = []
    left: list[tuple[Path, str]] = []
    for path, is_current in targets.items():
        if not occupied(path):
            continue
        twin = next((keep for keep in staying if same_file(path, keep)), None)
        if twin is not None:
            left.append((path, _reaches_reason(twin, root)))
            continue
        if not is_generated(path, host):
            # An unstamped file at a previous name was never ours to report.
            if is_current:
                left.append((path, classify(path, host, "", mode)[1]))
            continue
        removed.append(path)
        if not dry_run:
            _unlink(path, with_dir=path.parent in skill_dirs)
    carried: list[Path] = []
    if names and mode == "local":
        for art in remaining:
            for harness in host.harnesses_for(art.kind):
                path = artifact_path(host, art, mode, root, harness)
                if not _is_full(path, host) or any(
                    same_file(path, artifact_path(host, art, m, root, harness))
                    for m in location_modes(host, root)
                    if m != mode
                ):
                    continue
                carried.append(path)
                if not dry_run:
                    write_artifact(host, art, mode, root, harness, named=True)
    return UninstallReport(
        host,
        mode,
        root,
        tuple(removed),
        tuple(left),
        kept,
        tuple(carried),
        names,
        dry_run,
    )


def uncarried_skills(host: Host, root: Path, names: Sequence[str]) -> list[str]:
    """The skills outside ``names`` that a full local install left at ``root``.

    A repository that names the skills it checks carries those. Another skill's
    stub that no named install wrote is then one nobody decided to keep, which a
    named check does not otherwise mention. Empty for a host with no local
    location at ``root``.
    """
    if "local" not in location_modes(host, root):
        return []
    return [
        skill.name
        for skill in host.skills
        if skill.name not in names
        and any(
            _is_full(artifact_path(host, skill, "local", root, harness), host)
            for harness in host.harnesses_for(skill.kind)
        )
    ]


def skill_stub_paths(host: Host, root: Path) -> list[tuple[Skill, Mode, Harness, Path]]:
    """Every skill stub location, for callers that narrate state."""
    modes = location_modes(host, root)
    return [
        (skill, mode, harness, artifact_path(host, skill, mode, root, harness))
        for skill in host.skills
        for mode in modes
        for harness in host.harnesses_for(skill.kind)
    ]

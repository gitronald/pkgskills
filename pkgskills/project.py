"""Whether a repository requires a host, read from its own requirements.

A local stub calls the host through ``uv run``, which finds the command in the
repository's environment. A clone has that environment only when the repository
requires the host, so a stub committed without the requirement fails for
whoever cloned it. :func:`unrequired_reason` is how an install and a check say
so before that happens.

The answer comes from parsed requirements, never from a search of a file's
text: a name in a comment, or one that merely begins with the host's, is not a
requirement.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from pathlib import Path

from pkgskills.host import Host

LOCK_FILE = "uv.lock"
PROJECT_FILE = "pyproject.toml"

#: The prefix whose command comes from the repository's environment. A host
#: that sets another has said where its command comes from, and is not judged.
ENVIRONMENT_PREFIX = "uv run"

_SEPARATORS = re.compile(r"[-_.]+")
_REQUIREMENT_NAME = re.compile(r"\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)")


def normalize(name: str) -> str:
    """``name`` as distribution names are compared: lowercase, one separator."""
    return _SEPARATORS.sub("-", name).lower()


def _table(value: object) -> dict[str, object]:
    """``value`` when it is a table, else an empty one."""
    return value if isinstance(value, dict) else {}


def _items(value: object) -> list[object]:
    """``value`` when it is an array, else an empty one."""
    return value if isinstance(value, list) else []


def _load(path: Path) -> dict[str, object] | None:
    """The parsed table at ``path``, or ``None`` when it is absent or unreadable."""
    if not path.is_file():
        return None
    try:
        with path.open("rb") as file:
            return tomllib.load(file)
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return None


def _requirement_names(entries: object) -> set[str]:
    """The names of the requirement strings in ``entries``.

    Anything that is not a string is skipped: a dependency group may hold an
    ``include-group`` table, which names another group and no distribution.
    """
    names: set[str] = set()
    for entry in _items(entries):
        if isinstance(entry, str):
            found = _REQUIREMENT_NAME.match(entry)
            if found:
                names.add(normalize(found.group(1)))
    return names


def locked_names(lock: Mapping[str, object]) -> set[str]:
    """Every package a lock file lists, the project itself included.

    The list is the resolved set, so it holds a host that arrives only through
    another dependency.
    """
    names: set[str] = set()
    for package in _items(lock.get("package")):
        name = _table(package).get("name")
        if isinstance(name, str):
            names.add(normalize(name))
    return names


def declared_names(project: Mapping[str, object]) -> set[str]:
    """Every distribution a project file requires directly, and its own name.

    The dependencies, each optional group of them, the dependency groups, and
    the older ``tool.uv.dev-dependencies``. The project's own name counts: a
    host that commits its own stub runs from its own checkout.
    """
    table = _table(project.get("project"))
    names = _requirement_names(table.get("dependencies"))
    for entries in _table(table.get("optional-dependencies")).values():
        names |= _requirement_names(entries)
    for entries in _table(project.get("dependency-groups")).values():
        names |= _requirement_names(entries)
    uv = _table(_table(project.get("tool")).get("uv"))
    names |= _requirement_names(uv.get("dev-dependencies"))
    own = table.get("name")
    if isinstance(own, str):
        names.add(normalize(own))
    return names


def unrequired_reason(host: Host, root: Path) -> str | None:
    """Why the repository at ``root`` does not require ``host``, or ``None``.

    ``None`` when it does, and for a host whose local prefix is not the default
    ``uv run``, which this cannot judge.

    The lock file decides when there is one that parses, since it lists what a
    clone's environment will hold. Otherwise the project file does. With
    neither, nothing gives a clone the host, and that is the reason returned.
    Both files are looked for at ``root`` only.
    """
    if host.local_prefix != ENVIRONMENT_PREFIX:
        return None
    wanted = normalize(host.dist)
    for name, read in ((LOCK_FILE, locked_names), (PROJECT_FILE, declared_names)):
        parsed = _load(root / name)
        if parsed is not None:
            return None if wanted in read(parsed) else f"{name} does not list it"
    return f"there is no {LOCK_FILE} or {PROJECT_FILE} that can be read"

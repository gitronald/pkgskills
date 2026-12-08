---
id: 19
slug: install-path-hardening
status: done
branch: feature/019-install-path-hardening
created: 2026-12-07T20:19:26-08:00
concluded: 2026-12-07T21:12:13-08:00
pr: https://github.com/gitronald/pkgskills/pull/42
---

# Harden install and check against aliased and odd paths

## Plan

### Goal

A review of the install core read several ways an unusual filesystem state makes
`install` or `--check` write, delete, or recommend deleting the wrong file. None
comes from a recent change. Reproduce each, fix the ones that are real, and close
the rest with the reason.

### Status of the findings

Every item below was found by reading the code at the commit that merged plan
017, in a sandbox that could not run it. **None is reproduced yet.** Step 1 is a
failing test for each, and an item that cannot be made to fail is closed in the
Log as not real.

### Findings to reproduce

1. **Two paths, one file.** A repository whose `.agents` (or `.claude/skills`)
   directory is a symlink to the global one. A global install writes the stub,
   then `remove_stale_local` reaches the same file through the repository path
   and unlinks it, and the install reports success. `root_is_home` compares the
   two roots and does not see an alias below them. The same aliasing lets a named
   local install overwrite another skill's stamped stub when one skill directory
   links to another
2. **Names that differ only by case.** On a case-insensitive volume, a skill with
   `previous_names=("Tidy",)` beside a current skill `tidy` passes validation, and
   `remove_previous` unlinks the live `tidy` stub through the old name. The check
   can call that stub `stale`
3. **A global path that is occupied and is not an install.** A directory, or a
   dangling symlink, at a skill's global `SKILL.md` path counts for
   `installed_mode` and `stale_local`. A correct local copy then reads `stale`,
   and the check prints `remove:` for the only usable copy
4. **`--force` on a directory.** The check advertises `--force` for a target that
   is a directory. The forced install skips the guard, writes the placements
   before it, and raises `IsADirectoryError` at that one, leaving the selection
   partly installed
5. **A declared line whose key has padding, or starts with `#`.** It passes
   validation, never matches on read, and is appended again by every install
6. **Line endings.** Appending a declared line to a file with CRLF endings writes
   the whole file back with LF
7. **`permissions --local --apply` through a symlink.** When the repository's
   local settings file links to the user-wide one, the command writes the granted
   rules through the link and reports the local path
8. **A flagless check with one harness's copy missing.** With a skill installed
   locally for two harnesses and one stub deleted, the check assigns the missing
   row to the host's first mode, and its repair installs there and removes the
   surviving local copy of the other harness
9. **`extra_checks` sees a different mode from the two check commands.** A
   local-only host's own check passes `"local"`, and the cross-host
   `pkgskills check` passes `None`, so a callback that reads the mode can gate in
   one and not the other
10. **Advice a host cannot follow.** A global-only host whose CLI is off `PATH`
    is told to re-run with `--local`, which it refuses

### Approach

- Resolve paths before comparing them wherever a removal or an overwrite is
  decided: two artifact paths that resolve to one file are one file. Start from
  `remove_stale_local`, `remove_previous`, and `guard`, and reuse one helper
- Treat "occupied" and "an install is there" as different questions. A directory
  or a dangling link is occupied and is not an install
- Validate at declaration what can be validated: a line key, and previous names
  compared case-insensitively against current ones
- Make a forced install check that every target can be written before the first
  write, as the unforced guard does

### Out of scope

- Windows path semantics beyond case-insensitivity
- What a carried skill needs, which is plan 018's

### Implementation order

1. A failing test per finding, in the order above. Close in the Log any that does
   not fail
2. The shared resolve-then-compare helper, and findings 1 to 3
3. Findings 4 to 6, each small and separate
4. Findings 7 to 10
5. Changelog under `[Unreleased]`, as fixes

### Risks

- **Resolving paths changes behaviour at `$HOME`.** The existing `root_is_home`
  cases are pinned by tests and must still pass unchanged
- **Findings read and not run may be wrong.** Step 1 exists so that no fix is
  written for a failure nobody has seen

## Log

- **2026-12-07T20:27:48-08:00** — Finding 1 is reproduced, for rules, with a real host against the build at 6fab20e.
  - Setup: a scratch home whose `.claude/rules` is a link to a directory elsewhere, and a scratch repository whose `.claude/rules` is a link to the home's. Then `planners install --global` run inside that repository.
  - Result: it prints `wrote` for both rules, then `removed stale local .claude/rules/planners.md` and `planners-core.md`, exits 0, and the directory both links reach is empty. The global rules it had just written are gone.
  - The same layout without the repository link (the home's `skills` and `rules` linked into a dotfiles repository, installs run from that repository's root and from another repository) installs and checks `ok`, and deletes nothing.
  - Not run: the skill-directory variant of the alias, and the other nine findings.
- **2026-12-07T21:02:48-08:00** — Activated.
  - Branch: `feature/019-install-path-hardening`
  - Base: `dev` at `6f68eca`
  - Worktree: `.worktrees/019-install-path-hardening`
  - PR: pending
- **2026-12-07T21:06:20-08:00** — All ten findings reproduced as failing tests, then fixed. None was closed as not real.
  - `same_file` is the shared test: two paths that both exist and are one file on disk. Removal of stale and renamed copies, the check's rows, the shadow and loads-beside notes, and the guard all ask it.
  - The guard refuses, with or without force and before any write, a directory at a target and a target that is another artifact's file. `ForeignArtifactError` carries `forceable`, and the check prints `blocked:` for a directory.
  - Finding 2 was fixed at removal and at the check, not at validation: a host may rename a skill by case alone, which is a real rename on a volume that keeps case.
  - Finding 3: `installed_mode` and `stale_local` ask for a file at the global path. The check's rows still show whatever is there.
  - Finding 8 changes one pinned result: a copy missing for one harness is judged where the other harness holds its own.
  - One real host was run with a repository rules directory linked to the home's, the layout that deleted its rules before: the global install kept both and the check read ok.
  - Not verified: a volume that ignores case. The test stands a link in for it, which exercises the same comparison.
- **2026-12-07T21:06:26-08:00** — PR opened: https://github.com/gitronald/pkgskills/pull/42
- **2026-12-07T21:06:28-08:00** — Implemented: 2 commits ahead of `dev`.
- **2026-12-07T21:12:14-08:00** — Close gate: a full review of the branch's diff by a second reader, posted to the PR.
  - Review follow-up: five findings, all actioned with tests. The one that mattered was a regression in this branch: the guard refused a target that was the same file as the same artifact's copy for another harness, so linked harness directories could install once and never again. It now compares against other artifacts only.
  - Also fixed: the check's hints now use the guard's own test, so no `repair:` is printed for an install that would be refused; a `blocked:` line names the forced install beside a foreign file; an appended line takes the ending of the file's last line; the guard reads one file identity per path.
  - Checks at the tip: ruff, format, pyrefly, and the suite (619 passed).
  - Not verified: a volume that ignores case, Windows, and timing on a network mount.

## Retrospective

- All ten findings were real. They came from a reader that could not run the
  code, and writing a failing test for each first cost little and meant no fix
  was written on trust
- One question, whether two paths are one file on disk, settled the three
  findings that could delete a file. Comparing paths as written was the common
  cause
- The first form of the new guard was too broad and broke a working layout,
  harness directories linked to each other. The fixtures had no such layout, so
  the suite passed. A review that ran the old and new code side by side found it
- Validation was the wrong place for the case-insensitive name: a rename by case
  alone is legitimate where case is kept. The check belongs where the file is
- A link stands in for a case-insensitive volume in the tests. That exercises
  the comparison and not the volume, which stays unverified

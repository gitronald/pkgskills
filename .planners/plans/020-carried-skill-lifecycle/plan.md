---
id: 20
slug: carried-skill-lifecycle
status: done
branch: feature/020-carried-skill-lifecycle
created: 2026-12-07T21:32:25-08:00
concluded: 2026-12-07T22:35:34-08:00
pr: https://github.com/gitronald/pkgskills/pull/44
---

# Drop skills a repository no longer carries, and run a carried stub without the host

## Plan

### Goal

Plans 017 and 018 let a repository carry one skill of several, and marked the
files a named install writes so later runs leave them alone. Two parts of that
story have no answer yet: how a repository gets from a full install to carrying
one skill, and whether a carried stub works for the person it was committed for,
who cloned the repository and has not installed the host.

### What is there today

- A named install writes a file with the stamp key `pkgskills-scope: "named"`,
  unless a full install's file is already there, which it leaves without the key
- A full install writes every file without the key
- Nothing removes a generated file except a global install (local copies of a
  kind loaded from both places, unless carried) and a rename (previous names).
  Plan 017 put "removing a skill that was installed and is no longer wanted" out
  of scope
- So a repository that once ran `install --local` has every stub, none carried.
  To carry one, its owner deletes the others by hand, deletes the one to keep,
  and installs it again by name. No command says so, and a named check does not
  mention the files left behind
- A local stub calls the host through `Host.local_prefix`, `uv run` by default.
  `uv run <cli>` finds the command in the repository's own environment or on
  `PATH`. A clone of a repository that does not depend on the host, on a machine
  where the host is not installed as a tool, has neither

### Not verified

Whether a carried stub fails in that last case was reasoned from how `uv run`
resolves a command and was not run. The first step is to run it: a fresh clone,
a `PATH` without the host, the stub's own command.

### Decisions

1. **How a repository drops skills.** Candidates:
   - **A flag on a named install**: `<cli> install --local NAME --only` removes
     the host's generated local files outside the selection, and marks the
     selection carried. One command for "this repository carries only these"
   - **A separate command**: `<cli> uninstall [NAME]...` removes generated files
     for the named skills, or for everything. Composes with what exists, and is
     the more familiar verb
   - **Both**

   Recommended: the separate command, with the flag left out until it is asked
   for. Removal is easier to reason about as its own step, and it also answers
   "remove this host from this repository", which nothing does today
2. **What an uninstall may delete.** Only a plain file the host generated, as
   `remove_stale_local` and `remove_previous` already require, never a foreign
   one. Whether it removes the rules and agents a skill needs when no remaining
   skill needs them, and whether it touches declared lines and what
   `after_install` wired
3. **Which location.** `--local` or `--global` as on install, with the host's
   default. An uninstall at the global location affects every repository, so
   decide whether it needs a second confirmation or just the flag
4. **Turning a full install's file into a carried one.** Since a named install
   leaves it alone, there is no direct way. Either the uninstall of the others
   marks what remains, or a named install gains a flag that says "carry this"
5. **A carried stub on a machine without the host**, if step 1 shows it fails.
   Candidates: a per-skill prefix (`Skill(..., local_prefix="uvx --from <dist>")`),
   so a carried skill can call the host without it being installed; a host-wide
   prefix the host already controls, documented for this case; or a stub that
   says how to get the host when its command is not found, which it partly does

### Out of scope

- Uninstalling the package itself
- A volume that ignores case and Windows paths, beyond what plan 019 covered. The
  same-file comparison was run once on a Windows-side folder, where two names
  differing by case compared as one file

### Implementation order

1. Run the carried stub in a clone without the host, and record the result
2. Settle decisions 1 to 4 with the owner, and 5 if step 1 calls for it
3. `artifacts.py`: the removal, with the same generated-only test the existing
   removals use, and the same-file test from plan 019 before any unlink
4. `cli.py`: the command, with what it removed printed one path per line, and a
   refusal that names any foreign file it left
5. Tests: a full local install reduced to one carried skill, an uninstall that
   meets a foreign file, a needed rule shared by a remaining skill, and the
   global location
6. Docs and changelog

### Risks

- **A command that deletes files.** It removes only what the host's stamp says
  the host wrote, and prints each path. A test pins that a hand-written file at
  a skill's path survives
- **A shared need.** Removing one skill must not remove a rule another installed
  skill needs. The selection logic in `Host.select` already knows the needs

## Log

- **2026-12-07T21:35:49-08:00** — Step 1 run: a carried stub's command fails on a machine without the host.
  - Setup: an empty scratch repository with no project file, a scratch home, and a `PATH` holding `uv` and the system directories only, so the host's CLI is not on it.
  - Command: the check line a carried stub prints, `uv run <cli> install --local --check <skill>`.
  - Result: `error: Failed to spawn: <cli>`, cause `No such file or directory (os error 2)`, exit 2. The same holds for the stub's `skill` command, which goes through the same prefix.
  - So decision 5 is needed. The stub's last line does say the host is not installed when the command is not found, but the check line comes first and fails the same way.
  - Not run: any candidate fix. A prefix that fetches the host (`uvx`) needs the host published and a network call, which this run did not make.
- **2026-12-07T21:47:57-08:00** — Decision 5 is settled by the owner, replacing its candidates. No per-skill prefix and no change to the stub's text.
  - The reason: a stub is written by the host's own install, so the host is present wherever a stub is written, and a clone gets the host from the repository's environment when the repository depends on it. A survey of repositories that commit generated stubs found they declare the host. The failure in step 1 is a repository that commits a stub without that dependency.
  - What to build: a local install warns, and `install --check` notes without failing, when the repository does not require the host. Only for a host on the default `uv run` prefix.
  - How it is decided: from the requirements, parsed, never a text search. The lock file's package list when there is one, since it includes a host that arrives through another dependency. Otherwise the project file: `project.dependencies`, `project.optional-dependencies`, `dependency-groups`, the older `tool.uv.dev-dependencies`, and the project's own name, for a host that commits its own stub. Names are compared normalized. A repository with neither file gets the warning.
  - The stub's text stays as it is. Its last line already covers a command that is not found, and a change would make every committed local stub read drifted for little gain.
  - This leaves the plan with two parts: the command that drops skills, and this check.
- **2026-12-07T21:59:35-08:00** — Activated.
  - Branch: `feature/020-carried-skill-lifecycle`
  - Base: `dev` at `34abd46`
  - Worktree: `.worktrees/020-carried-skill-lifecycle`
  - PR: pending
- **2026-12-07T22:01:31-08:00** — The requirement check is built: a local install warns, and a check notes without failing, where the repository does not require the host. The lock file's package list decides when it parses, else the project file, and a lock that does not parse falls back to the project file. Both are read at the repository root only. A check notes it only where a local copy is in place.
- **2026-12-07T22:01:40-08:00** — PR opened: https://github.com/gitronald/pkgskills/pull/44
- **2026-12-07T22:15:13-08:00** — Decisions 1, 3, and 4 are settled by the owner. Decision 2 is open on one point.
    - Decision 1: a separate command, `<cli> uninstall [SKILL]...`. No `--only` flag on a named install.
    - Decision 3: `--local` or `--global` as on install, with the host's default. At either location the command removes nothing without `--yes` (`-y`): without it, it lists what it would remove and exits 1.
    - Decision 4: a named local uninstall marks what remains as carried. No `--carry` flag on a named install.
    - Decision 2, settled part: only a plain file the host generated is removed, never a foreign one.
    - Decision 2, open: the owner asked why the recommendation leaves the declared lines in place. Until that is answered the command leaves them and names each one in a note.
- **2026-12-07T22:19:09-08:00** — The uninstall command is built, with the declared lines left in place while decision 2 is open on them.
    - `<cli> uninstall [SKILL]... [--local/--global] --yes`. Without `--yes` it lists what it would do and exits 1 when there is anything to do.
    - A named uninstall keeps a rule or agent that a skill still installed at the location needs, and does not touch one that no named skill needs. A skill counts as installed when anything sits at its path, generated or not.
    - Before each unlink a path is compared, as a file, with every file that stays: the other location's copies and the files of the artifacts not being removed. A match is left and named.
    - A departure from step 4 of the order: a foreign file left in place is named in a note and the command exits 0, not 1. No flag could make it pass otherwise, since nothing deletes a foreign file.
    - Marking what remains as carried rewrites those files from the current render, so a remaining file that had drifted is repaired by it. Only the skills still installed and what they need are marked.
    - Added beyond the order: a named check notes another skill's stub left by a full local install and prints the uninstall for it, which the plan lists as missing today.
    - Run for real in a scratch repository with the fixture host: full local install, named check, uninstall of one skill without and with `--yes`, named check again, full uninstall. Each printed what the tests expect.
- **2026-12-07T22:19:49-08:00** — Merged dev (PR #45, names before options in the printed install commands) with one conflict, in the changelog, where both sections were kept. The printed uninstall command follows the same order. Full checks at ed50f02: ruff check and format clean, pyrefly 0 errors, 660 tests passed, coverage 99.22 percent. Not marked implemented: decision 2 is still open on the declared lines.
- **2026-12-07T22:36:02-08:00** — Decision 2 is settled by the owner, and the review gate has run on PR 44.
  - Decision 2: uninstall leaves the declared lines in place, as built, and a full uninstall names each one in a note. The reasons the owner was given: a line carries no stamp, so the host cannot tell a line it appended from one the repository's owner wrote. The line is in the repository whatever the mode, so a global uninstall would edit whichever repository it is run in. And the file a line protects, a generated index, stays after an uninstall and still wants the attribute.
  - Review follow-up: a medium review raised 9 findings after verification, 4 confirmed and 5 plausible, none a wrong result. It is posted on the PR.
  - Actioned: `uninstall` builds its paths in one walk where it had three. The unlink that takes a skill's empty directory with it is one helper, which `remove_previous` uses too. `install_command` and `uninstall_command` share the rule for the location flag. The uninstall tests' path helper lost an argument it never read. None of these changes behavior, so no test was added, and the existing tests pass unchanged.
  - Conscious no-ops: a removal that fails partway reports only the path that failed, as the existing removals do, and a dry run lists every path first. `kept` repeats a short split of the selection. `_installed_skills` and `uncarried_skills` keep their own walk, since the shared one gives no per-skill grouping. The same-file comparison is quadratic over a few dozen paths. The note for other skills left by a full install stays inline in `run_check`.
  - Full checks at 757158d: ruff check and format clean, pyrefly 0 errors, 660 tests passed, coverage 99.22 percent.

## Retrospective

- Running the unverified claim first paid for itself. The carried stub did fail without the host, as reasoned, but seeing the failure moved the fix: the fault was a repository that commits a stub without requiring the host, so all three candidates for decision 5 (a per-skill prefix, a host-wide prefix, a longer stub) gave way to a warning read from the requirements.
- The decisions were settled while the code was being written, not before activation, and one of them stayed open past the last commit. That left the plan built but not marked implemented until the close. A plan that lists decisions should have each one answered, or handed to someone by name, before it is activated.
- Two departures from the order held up. A foreign file left in place is a note and exit 0, since no flag could ever make the command pass otherwise. And a named check now points at the uninstall when a full install's stubs are still there, which is the gap the plan's own "what is there today" described and its order forgot.
- Every confirmed review finding was duplication inside the new function or beside an existing one: the same path walk written three times, an unlink step copied from `remove_previous`, a flag rule copied from `install_command`. A removal written next to two existing removals should start from what they share.
- Leaving the declared lines alone follows from a choice made long before this plan: a line carries no stamp. Anything a host writes without a record of having written it cannot be safely taken back, and that is worth weighing the next time something unstamped is added.

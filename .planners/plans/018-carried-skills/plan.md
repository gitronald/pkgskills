---
id: 18
slug: carried-skills
status: done
branch: feature/018-carried-skills
created: 2026-12-07T20:19:26-08:00
concluded: 2026-12-07T21:01:29-08:00
pr: https://github.com/gitronald/pkgskills/pull/41
---

# Make a carried skill check and survive on its own

## Plan

### Goal

Plan 017 let an install, and its check, name a subset of a host's skills, so a
repository can carry one skill of several. A review of the merged work found the
carried case still unfinished in five places. Finish it, so a skill committed to
a repository checks clean, repairs itself narrowly, and is left alone on a
machine that also has the host installed globally.

### What the review found

Each was reproduced against the fixture hosts or a real host unless marked.

1. **The stub's own self-check undoes the narrowing.** A generated stub tells its
   reader to run the bare `<cli> install --check`, and to run the bare install
   when that is not `ok`. In a repository that carries one skill of several, the
   bare check exits 1 on the skills left out, and the repair it prints writes all
   of them, the declared lines, and runs `after_install`. The note plan 017 added
   names the right command, and the stub's prose points past it
2. **A global install still deletes half of what a repository carries.**
   Decision 3 of plan 017 exempted the kinds a harness shadows. A Codex skill
   copy, and a rule or agent a carried skill `needs`, are loaded from both places,
   so they read `stale` beside a global install, and the next global install run
   in that repository removes them from its working tree. Until then the named
   check fails there
3. **Printed bodies take their prefix from the host, not the skill.**
   `installed_mode` answers once for the whole host, in the host's mode order. With
   one skill local and another global, `<cli> skill <name>` can print bare
   commands inside a body whose stub runs `uv run <cli>`, or the reverse
4. **`pkgskills check` cannot be narrowed.** The cross-host check passes no names,
   so it exits 1 in every repository that carries a skill
5. **Nothing removes a skill that was installed and is no longer wanted.** A
   repository that once ran `install --local` and now wants to carry one skill has
   no command to drop the rest, and a named check does not mention them. Plan 017
   left this out of scope; narrowing makes it a routine need

Also to settle here: plan 017 made a named install skip the declared lines and
`after_install`, and a named check skip the lines and `extra_checks`. That was
decided in implementation and never confirmed. It leaves a carried skill with no
way to get a hook it depends on.

### Decisions

1. **What the stub's self-check says.** Candidates:
   - **Always named**: every stub checks itself and what it needs, and repairs
     only that. Simple, and right for a carried stub. A stub from a full install
     then stops reporting drift in the host's lines, its `extra_checks` rows, and
     any rule it does not declare a need for, which a host with one skill and
     several rules relies on today. Every installed stub reads `drifted` once
   - **Named only when the install was named**: the stub records how it was
     installed, and renders its check to match. A full install keeps the bare
     check. The check must then know which render to compare a stub against, so
     the narrowing has to be readable from the file (a stamp key)
   - **Bare, with the check itself made tolerant**: no change to the stub; the
     bare check stops failing on skills absent from a repository that carries
     others. Plan 017's decision 2 rejected this, since it hides a deleted stub

   Recommended: the second. It keeps a full install's stub as it is, costs no
   drift for existing installs, and gives the carried stub a check and a repair
   that match what was installed
2. **What a global install removes beside a carried skill.** Candidates: remove
   a local copy only on a real switch of mode (the install found the host
   resolved to `local` before it wrote), the line plan 008 drew for resyncing;
   never remove a copy whose stamp records a named install, if decision 1 adds
   that key; or leave it as it is and document that carrying is for Claude Code.
   Recommended: the stamp key, if decision 1 takes it, since the file then says
   it is meant to stay and nothing reads git
3. **Whether a kept local copy of a both-loaded kind is still `stale`.** A carried
   Codex stub beside a global one is a live duplicate with the same text. Decide
   whether the check calls it `ok` with a note, as it does a shadowed stub
4. **Mode resolution per skill.** `installed_mode` gains an optional artifact, and
   `skill`, `doc`, and the stub render ask for the skill being printed
5. **Lines, `after_install`, and `extra_checks` on a named run.** Keep the skip,
   or call `after_install` with `InstallReport.names` set and let the host decide.
   Recommended: keep the skip until a host needs otherwise, and say so in the plan
6. **`pkgskills check`** judges only the skills present locally when a host has
   none at its global location, or takes names per host. To be decided
7. **Dropping skills.** A flag on `install` that removes the generated stubs a
   named install did not select, or a separate command. Could be its own plan

**Settled 2026-12-07.** The owner read the recommendations above and asked for the
plan to be implemented, so each recommendation stands, and the decisions that had
none are settled here so the work can start. Each is open to change at review:

1. The second candidate. A file written by an install narrowed to named skills
   carries one more stamp key that says so. A stub with that key renders its check
   and its repair with its own name. A file is judged against the render its own
   stamp names, so a full check does not call a carried stub drifted, and a full
   install's files stay byte-identical to today's
2. The stamp key. A global install does not remove a local copy whose stamp says
   it came from a named install, whatever its kind
3. Such a copy beside a global one is not `stale`. It reads on its own content,
   and the check notes that the global copy loads beside it
4. As written, with a fallback: an artifact that is installed nowhere resolves as
   the host does today
5. The skip stays
6. `pkgskills check` judges, for a host with a carried file at the repository,
   the skills present at some location, and everything for any other host. A
   repository whose only carried stub was deleted has no carried file left, so it
   gets the full check and its failure
7. Not here. Dropping skills deletes files on a rule that needs its own design, so
   it is left for a plan of its own

### Out of scope

- Path aliasing, directories at a target, and case-insensitive names, which are
  plan 019's
- How a local stub calls the CLI where the host is not a dependency of the
  repository (`local_prefix`). Confirm with one real host whether the carried
  stub runs in a fresh clone, and open a plan if it does not

### Implementation order

1. Settle decisions 1 to 3 with the owner, and record the answers here
2. `stamp.py` and `rendering.py`: the key that records a narrowed install, if
   decision 1 takes it, and the stub's check and repair lines
3. `artifacts.py`: removal and `stale` as decisions 2 and 3 settle, and
   `installed_mode` per artifact
4. `cli.py`: `skill` and `doc` printing by the skill's mode, and `pkgskills check`
5. Tests for each numbered finding above, written from its reproduction
6. Run one real host against the branch before closing, which plan 017 did not
7. Docs and changelog

### Risks

- **A stamp change makes every installed file read `drifted` once.** A key written
  only for a narrowed install avoids that for full installs. A test pins that a
  full install's files are byte-identical before and after
- **A copy kept on purpose and a leftover look alike.** Each rule in decision 2
  names the case it stops cleaning up

## Log

- **2026-12-07T20:53:16-08:00** — Activated.
  - Branch: `feature/018-carried-skills`
  - Base: `dev` at `854beae`
  - Worktree: `.worktrees/018-carried-skills`
  - PR: pending
- **2026-12-07T20:55:50-08:00** — Decisions 1 to 4 and 6 implemented, with tests for findings 1 to 4.
  - A named install writes a sixth stamp key, `pkgskills-scope: "named"`, on every file it writes. A stub carrying it renders its check and its repair with its own name. A full install's files are unchanged.
  - `check_artifact` renders the expected text the way the file's own stamp says, so neither kind of install reads drifted under the other kind of check.
  - `remove_stale_local` leaves a copy with that key, and such a copy is not `stale`. `doubled_carried` lists the ones a global copy loads beside, and the check prints a note for each.
  - `installed_mode` and `printing_mode` take the artifact being printed. `skill`, `rule`, and `agent` pass it. `doc` does not: a doc belongs to no one skill, so it still resolves as the host does.
  - `pkgskills check` judges the skills present at some location when the repository holds a carried copy.
  - A consequence worth knowing: a named install over a full local install turns that stub into a carried one, and a full install turns it back.
- **2026-12-07T20:55:56-08:00** — PR opened: https://github.com/gitronald/pkgskills/pull/41
- **2026-12-07T20:56:33-08:00** — Docs and changelog, and one real host run against the branch.
  - A host with four skills was run against this build in a throwaway repository and home: a named local install, the check line its stub prints (exit 0), a global install run in that repository (nothing removed), then the named and the bare check (both `ok`, with the shadow note and the loads-beside note).
  - Not shown by that host: the per-skill printing prefix, since its bodies print the same command in either mode. The fixture tests cover it.
  - Not verified: whether a carried stub runs in a fresh clone on a machine where the host is neither a dependency nor installed as a tool. The stub calls the host through the local prefix, which needs one of the two.
  - Decision 7 (dropping skills) is not done here, as settled.
- **2026-12-07T20:56:45-08:00** — Implemented: 3 commits ahead of `dev`.
- **2026-12-07T21:01:30-08:00** — Close gate: a full review of the branch's diff by a second reader, posted to the PR.
  - Review follow-up: three findings, all in the cross-host check. Two fixed with tests: it narrowed whenever a carried file existed, which hid a missing rule or line once every skill was installed, and it read carried files at the local path only, so a named global install failed everywhere but the home directory. It now narrows only while some skill is installed nowhere, and reads every location.
  - Conscious no-op: a named check's repair names the skill, and a named install marks what it writes as carried, so repairing a full-install stub that way makes it a carried one until the next full install.
  - Checked and clean: full-install renders are byte-identical to the base for every fixture artifact and mode; the scope key is read only from a whole current stamp for the same host.
  - Checks at the tip: ruff, format, pyrefly, and the suite (592 passed).

## Retrospective

- One stamp key answered three of the plan's decisions. The stub's self-check,
  what a global install removes, and what counts as stale all needed the same
  fact, that a file was written by a named install, and nothing else recorded it
- Writing the key only for a named install kept every existing install
  byte-identical, which was checked by rendering every fixture artifact on both
  branches. A key on every file would have cost each host a round of drift
- The cross-host check was the weak part. Its first form narrowed on the mere
  presence of a carried file and hid missing rules and lines. The review caught
  it, and the rule that survived is narrower: only while a skill is absent
  everywhere
- Left open: a named install over a full one converts the files it rewrites, a
  doc prints with the host's prefix and not a skill's, dropping skills has no
  command, and a carried stub is untested on a machine without the host
- Running a real host before closing, which plan 017 skipped, took one command
  and would have shown that plan's stub problem on the day

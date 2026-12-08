---
id: 17
slug: install-by-name
status: done
branch: feature/017-install-by-name
created: 2026-12-07T18:17:54-08:00
concluded: 2026-12-07T19:27:48-08:00
pr: https://github.com/gitronald/pkgskills/pull/40
---

# Install a named subset of a host's skills

## Plan

### Goal

`<cli> install` writes every artifact a host ships, in the mode asked for. A host
whose skills do not all belong in the same place has no way to say so, and neither
does the person running the install. Let an install, and the check that follows it,
cover a named subset of a host's skills, so one skill can be carried by a repository
without the rest.

### What prompted it

`repotemplates` ships four skills. Three act on other repositories, so a global
install suits them. The fourth, `setup-symlinks`, acts on the repository it is run in
and is meant to be committed there, so anyone who clones the repository can use it.
`repotemplates install --local` writes all four stubs into that repository. Its plan
020 (item 2) asks whether the install should take a skill name, and the answer has to
come from here: `repotemplates install` is the command `pkgskills.register` mounts.

Any host with a mix of repo-scoped and machine-scoped skills has the same gap.

### What is there today (0.6.5a0)

- `artifacts.install(host, root, mode)` writes `host.placements()`, every artifact
  for every harness. There is no selection
- The registered command in `cli.py` takes `--local/--global`, `--check`, and
  `--force`, and no name
- `artifacts.check` walks `host.artifacts`. An artifact present at neither location
  reports `missing`, so a repository that carried one skill of four would fail
  `--check` on the other three
- `Host.modes` is the host's, not a skill's. `Skill` has `name` and `sources` and no
  scope of its own
- Two behaviours work against a stub a repository carries on purpose, on a machine
  that also has the host installed globally:
  - `remove_stale_local` runs after every global install and deletes each local copy
    the host generated under the current root. Running `<cli> install` inside such a
    repository removes its committed stub
  - `shadowed_skills` reports the local stub as inert, since the global skill of the
    same name wins under Claude Code's precedence. That is true and harmless when the
    two say the same thing, and the report reads as a fault
- `Host.local_prefix` (default `uv run`) already lets a host choose how a local stub
  calls its CLI. It is one value for the host, so it is not part of this plan. A host
  that wants a local stub to run where the package is not a dependency sets it

### Decisions

1. **How a subset is named.** Three candidates:
   - **A name on the command**: `<cli> install --local --skill <name>`, repeatable.
     Simple, and the person decides. The selection is not recorded anywhere, so
     `--check` cannot tell a skill left out on purpose from one that is missing
   - **A scope on the skill, declared by the host**: `Skill(..., modes=("local",))`,
     defaulting to the host's modes. `install --local` then writes only the skills
     that have a local mode, and `check` expects only those there. No flag and nothing
     to record, and the host's author, who knows which skills are repo-scoped, decides
     once. It cannot express a repository that wants one of several local-capable
     skills
   - **Both**: the declared scope sets what each mode covers, and a name narrows it
     further for one run

   Recommended: the declared scope first, since it fixes `check` with no new state,
   and the name on the command only if a host turns up that needs it. To be settled
   with the owner before step 2

   **Settled 2026-12-07, by the owner:** a name on the command, as a positional
   argument, and no declared scope. `<cli> install` installs everything, as it does
   today, and `<cli> install <name>` installs that one skill; more names may follow.
   The options keep their meaning beside a name (`install --local <name>`). The
   reason: a declared scope makes each host describe where its skills belong, which
   ties a host's release to this package's for something the person running the
   install can simply say. Hosts change nothing, and the capability arrives with
   the package. The recommendation above is kept as the record of what was weighed
2. **What `check` expects after a subset install.** With a declared scope, each
   artifact is judged only at the locations its own modes name. With a name on the
   command and no record, the candidates are a `--skill` on `--check` as well, or a
   local check that judges only what is present. The second hides a stub that was
   deleted by mistake

   Added 2026-12-07, following decision 1: the name applies to the check as it does
   to the install, so `<cli> install --check <name>` judges that one skill and a
   check with no name judges everything. A repository that carries one skill checks
   it by name. Still to settle: whether a check with no name should say, for a
   skill missing locally while others are present, that a named check exists

   **Settled 2026-12-07, by the owner:** it should. A check with no name that finds
   some skills and not others still fails, and prints a note with the named check
3. **A carried stub on a machine with a global install.** A global install must not
   delete a local stub the host says belongs in the repository, and `check` must not
   call it stale or report it as a fault when it is shadowed. With a declared scope
   this follows: a skill whose modes include `local` is exempt from
   `remove_stale_local`, and a shadowed copy that matches its render is `ok`.
   Whether a skill may be both global and local at once (installed globally for its
   author, carried by a repository for everyone else) is the case to design for,
   since that is the one that prompted this

   Added 2026-12-07: with no declared scope, the host cannot say which local stubs
   are meant to stay, so the rule has to come from what is on disk. Candidates: a
   global install never removes a local copy that is tracked by git; or it stops
   removing local copies at all and reports them, leaving the removal to the
   person. The second is the smaller change and never deletes a committed file

   Revised 2026-12-07, after reading how this was decided before. The line between
   a local copy that is a leftover and one kept on purpose has been drawn three
   times, each time from what the harness does or what is on disk, never from a
   declaration:
   - Plan 002 (item 4) made a local copy beside a global install `stale` and gating
     only for kinds the harness loads from both places (rules, agents), because that
     copy is live in context. A skill was left as a note that does not gate: the
     global one shadows it, so the local stub is inert
   - Plan 008 met a local form kept on purpose under a global stub and could not
     tell it from a stale one by content. It resyncs only on a real switch of mode
   - Plan 014 fixed a global install that deleted stubs it had just written

   So `check` already treats a shadowed local skill as `ok`, and `install` deletes
   it all the same: `remove_stale_local` walks every placement, where `stale_local`
   asks the harness first. Neither candidate above is the recommendation now. The
   second would undo plan 002 for rules, where the leftover does harm. Recommended:
   `remove_stale_local` removes only the kinds `stale_local` would call stale, the
   ones loaded from both places, and leaves a shadowed kind alone. Removal then
   agrees with the check, a carried skill stub survives a global install, and
   nothing reads git or needs a declaration

   **Settled 2026-12-07, by the owner:** as recommended. `remove_stale_local`
   removes only the kinds loaded from both places
4. **Other artifact kinds.** Rules and declared lines are selected by the same
   means or always written. A rule that a repo-scoped skill depends on has to travel
   with it. Decide whether scope is a field on every `Artifact` or on `Skill` alone

   **Settled 2026-12-07, by the owner:** a named install writes the named skills and
   the rules and agents they depend on, and a named check judges the same set. The
   package had no record of which rule a skill depends on, so the host declares it:
   `Skill(..., needs=(...))`, empty by default. This is a declaration, which
   decision 1 avoided, and it is accepted here because it is optional: a host that
   declares nothing still gets named installs, of the skill alone. Of the six hosts
   surveyed, one ships rules and two have a hook; the rest ship only skills

   Decided in implementation, not put to the owner as a separate question: a named
   install writes no declared lines and does not call `after_install`, and a named
   check skips the lines and the host's `extra_checks`. Those set the repository up
   for the host as a whole. To be confirmed at review
5. **Dispatcher skills.** A dispatcher's sources are subcommands of one skill and
   install as one stub. A subset is of skills, never of a skill's sources

### Out of scope

- How a local stub calls the CLI (`local_prefix`), which a host already controls
- Installing one host's skills from another host's command
- Removing a skill that was installed and is no longer wanted, beyond what the
  existing stale and previous-name handling does

### Implementation order

1. Settle decisions 1 to 4 with the owner, and record the answers here
2. `host.py`: the scope field, its validation against `Host.modes`, and
   `placements()` taking a mode
3. `artifacts.py`: `install`, `guard`, `check`, `remove_stale_local`,
   `shadowed_skills`, and `installed_mode` read the scope. `installed_mode` decides
   the prefix printed bodies use, so a repository carrying one local stub beside a
   global install must still resolve the way its stubs were rendered
4. `cli.py`: the `--skill` option, if decision 1 keeps it, with an unknown name
   refused before anything is written
5. Tests: a host with one local-capable skill of several, for install, check, a
   global install run inside a repository that carries the stub, and the shadowed
   case
6. Docs: the README's host guide and the changelog under `[Unreleased]`
7. After release, `repotemplates` declares `setup-symlinks` repo-scoped and raises
   its floor. That step is its plan 020's, not this one's

Revised 2026-12-07, after decision 1 was settled. Steps 2 and 7 fall away: there is
no scope field, and a host declares nothing. Step 3 becomes a filter by name passed
to `install`, `guard`, and `check`, with `remove_stale_local` changed as decision 3
settles. Step 4 is a positional `names` argument, not an option. A host gets the
capability by raising its floor on this package and nothing else

### Risks

- **A default that changes what existing hosts install.** The scope defaults to the
  host's modes, so a host that declares nothing installs exactly what it does today.
  A test pins that
- **`check` going quiet.** Narrowing what is expected at a location can hide a real
  gap. Each narrowing in decision 2 names the case it stops reporting
- **Several hosts depend on this package.** The change ships as a minor release, and
  each host takes it on its own schedule

## Log

- **2026-12-07T19:14:50-08:00** — Activated.
  - Branch: `feature/017-install-by-name`
  - Base: `dev` at `6d25d9a`
  - Worktree: `.worktrees/017-install-by-name`
  - PR: pending
- **2026-12-07T19:20:57-08:00** — Decision 3 built: remove_stale_local skips a kind the harness shadows, so a global install leaves a local Claude Code skill stub in place and still removes local rules, agents, and Codex skills. Two tests changed to the new line; suite passes (550).
- **2026-12-07T19:21:05-08:00** — PR opened: https://github.com/gitronald/pkgskills/pull/40
- **2026-12-07T19:27:29-08:00** — Named installs built. `<cli> install [SKILL]...` and `--check` take positional skill names; `Host.select` resolves them, with each skill's `needs`, and refuses an unknown name before any write. The filter runs through install, guard, check, shadowed_skills, remove_stale_local, remove_previous, and leftover_previous. A full check prints the named check when skills are partly present. Decisions 2 and 4 recorded above.
  - `installed_mode` is unchanged: beside a global install it resolves to global, which is how the stub that loads was rendered, and in a clone with only the carried stub it resolves to local
  - 24 tests in tests/test_install_by_name.py; suite 574 passed, coverage 99%; ruff and pyrefly clean
  - README section "One skill of several" and the changelog under Unreleased
- **2026-12-07T19:27:53-08:00** — Implemented: 4 commits ahead of `dev`.
- **2026-12-07T19:32:19-08:00** — Close gate: minimal review, at the owner's request. A general review of dev follows the merge and takes the place of the full gate here.
  - Checks on the branch tip: ruff check, ruff format --check, pyrefly, and the suite (574 passed, coverage 99.09%).
  - Diff skim against the base: no debug lines, no machine paths, no stray plan edits.
  - Still open for that review: whether a named install should skip the declared lines and after_install, and a named check the lines and extra_checks. No host has run against this build; only the fixture hosts have.

## Retrospective

- The plan recommended a scope declared on each skill and shipped the opposite: a
  name on the command and nothing declared. Three of the four decisions were
  settled by the owner before or during the work, and each recommendation was
  kept beside its answer, which made the reversals cheap to follow
- Decision 3 was answered by reading plans 002, 008, and 014. The line between a
  leftover and a kept copy had already been drawn by harness behaviour, and
  `remove_stale_local` was the one place that did not follow it. Reading the
  earlier plans first would have saved two rounds of candidates
- Decision 4 ended as an optional `Skill.needs`, the one declaration in a design
  that otherwise has none. It is cheap because a host that declares nothing
  behaves as before, and no surveyed host needs it today
- One choice was made in implementation and not asked: a named install writes no
  declared lines and runs no `after_install`. It goes to the review of the base
  that follows this close
- Next time, run one real host against the branch before closing. The fixtures
  cover the behaviour and not a host's own hooks

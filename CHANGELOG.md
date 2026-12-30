# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.9.1] - 2026-12-30

### Changed

- Maintenance: upgraded the project tooling to repotemplates 0.22.2 (the publish
  workflow checks that the tag names the built version, the ruff pre-commit hook at
  v0.17.8) and relocked the dependencies. No change to the package's behavior.

## [0.9.0] - 2026-12-30

### Added

- A prompt can include a shared fragment: a line `{{include <path>}}` in the body of
  a skill, doc, rule, or agent is replaced by that file's text, with the path relative
  to the host's `prompts` package. `{cli}` works inside a fragment. An include that
  does not resolve raises `SpecError`, and the commands exit 1 with the reason.
  A body that already holds the text `{{include` is now read as using it.
- `pkgskills.testing.assert_includes_resolve(host)` fails a host's tests on any include
  that does not resolve. `assert_prompt_commands` and `prompt_commands` read included
  fragments too.
- `pkgskills -V` is the short form of `--version`, which now answers before any other option or command is read.

## [0.8.0] - 2026-12-07

### Added

- `<cli> uninstall [SKILL]... [--local/--global] --yes` removes the files the host
  generated at one location: everything, or the named skills with the rules and
  agents only they need. Without `--yes` (`-y`) it lists what it would remove and
  exits 1. It deletes only a plain file the host generated, and names anything else
  it left at a path. A named local uninstall marks the skills that remain, and what
  they need, as carried, which takes a repository from a full local install to
  carrying some of the skills. Declared lines and `after_install` wiring are left in
  place. `uninstall` and `UninstallReport` are the function and its result, and
  `Host.uninstall_command` is the command as printed.
- A named check prints the uninstall to run while another skill's stub from a full
  local install is still in the repository.
- A local install warns, and `install --check` notes without failing, when the
  repository does not require the host, since a stub's `uv run <cli>` then fails in
  a clone. The requirement is read from `uv.lock` when there is one, otherwise from
  `pyproject.toml`, parsed and with names normalized. Only for a host on the default
  `uv run` prefix. `pkgskills.project.unrequired_reason` is the test.

### Changed

- A refusal or note about a path that is another file names that file from the
  repository root, as the other paths in the line are printed, and says it is
  reached "through a link or a name that differs only by case". An install's
  refusal prints the path it refused the same way, as does the message of the
  `ForeignArtifactError` an install raises. For such a path, a check and a
  refused install both say to remove the link if there is one, where the
  install said "remove it".

## [0.7.1] - 2026-12-07

### Changed

- The commands a named install prints and renders put the skill names right
  after `install`, before the options: `<cli> install NAME --local --check`,
  where 0.7.0 wrote `<cli> install --local --check NAME`. Both orders run. A
  stub from a named install under 0.7.0 reads `drifted` once, and its own
  repair line rewrites it; a full install's files are unchanged.

## [0.7.0] - 2026-12-07

### Added

- `<cli> install [SKILL]...`: an install, and `--check`, can be narrowed to named
  skills, so a repository can carry one skill of several. With no name both cover
  everything, as before. An unknown name is refused before anything is written.
  `install`, `check`, `guard`, `shadowed_skills`, `remove_stale_local`,
  `remove_previous`, and `leftover_previous` take `names`, and so do
  `Host.placements`, `Host.install_command`, and `Host.check_command`.
- `Skill.needs` names the rules and agents a skill does not work without. A named
  install or check covers them too. `Host.select(names)` returns the selection.
- `InstallReport.names`: the skills an install was narrowed to.
- A check with no name that finds some skills in the repository and others
  nowhere prints the named check to run instead. It still fails.
- A named install writes no declared lines and does not call `after_install`, and
  a named check skips the lines and the host's `extra_checks`. Those set a
  repository up for the host as a whole. The `repair:` and `overwrite:` lines of a
  named check carry the names that have something to repair.
- A file written by a named install carries one more stamp key,
  `pkgskills-scope: "named"`. Its stub checks and repairs itself by name, a global
  install leaves it in place whatever its kind, and it is not `stale` beside a
  global copy: `--check` notes the pair instead. Files from a full install are
  unchanged, and neither kind reads `drifted` under the other kind of check. A
  named install over a file from a full install leaves it without the key.
  `is_carried` and `doubled_carried` read it, and `render`, `render_stub`,
  `render_copy`, `render_stamp`, and `write_artifact` take `named`.
- `Doc.skill` names the skill a document belongs to, and `<cli> doc NAME` then
  prints with that skill's prefix.
- `installed_mode` and `printing_mode` take the artifact being printed, so
  `<cli> skill NAME` uses the prefix that skill's own stub does when one skill is
  local and another global. `rule` and `agent` do the same.
- `pkgskills check` runs as a named check of the skills present at some location
  where a named install's files exist and some skill is installed nowhere. With
  every skill present, or no such file, it is the full check.
- `Host` refuses a `Skill.needs` entry that is not one of its rules or agents, or
  that names more than one.

### Changed

- A global install no longer removes a local skill stub under Claude Code, where the
  global skill shadows it and the local one is inert. It still removes local copies
  of the kinds a harness loads from both places (rules, agents, Codex skills), which
  is the line `--check` already drew for `stale`. `InstallReport.removed` no longer
  lists such a stub.
- The note a local install prints for a stub a global copy shadows no longer says
  to remove it: a repository may carry that stub on purpose.

### Fixed

- A global install run in a repository whose `.claude` or `.agents` directory
  links to the global one deleted the files it had just written, taking the
  repository's path for a second copy. Two paths that reach one file now count as
  one, in the install, the removal of stale and renamed copies, and `--check`.
- A previous name that reaches a current file (through a link, or by case on a
  volume that ignores it) no longer removes that file or reads `stale`.
- A directory or a dangling link at a global path no longer counts as a global
  install, which had made a correct local copy read `stale` with a `remove:` line.
- `install --force` on a target that is a directory raised `IsADirectoryError`
  after writing the files before it. It is now refused before the first write,
  and `--check` prints a `blocked:` line in place of `overwrite:`.
- An install refuses a target that is a different artifact's file reached through
  a link, with or without `--force`, and `--check` says so on a `blocked:` line.
- A declared line's key with padding or a leading `#` is refused at declaration.
  It was appended again by every install.
- Appending a declared line uses the ending of the file's last line, and rewriting
  one keeps that line's own, where both used to rewrite the file with `\n`.
- `permissions --local --apply` refuses a local settings file that links to the
  user-wide one.
- A flagless `--check` judges a copy one harness is missing at the location
  another harness holds its own, so the repair restores it there.
- `pkgskills check` asks a one-mode host's `extra_checks` for that mode, as the
  host's own check does.
- A global-only host whose CLI is off `PATH` is no longer told to re-run with
  `--local`.

## [0.6.4] - 2026-11-13

### Changed

- Maintenance: upgraded the project tooling to repotemplates 0.15.0 (CI workflow and
  Dependabot updates, the ruff pre-commit hook at v0.17.3, a relocked ruff). No change
  to the package's behavior.

## [0.6.3] - 2026-11-01

### Fixed

- `precommit.wire` keeps each line's own ending in a config that mixes CRLF and LF,
  instead of rewriting the whole file as CRLF. New lines take the ending of the
  file's first line.

## [0.6.2] - 2026-11-01

### Added

- `HookReport.unsupported`: the config was read, but no block could be added with
  everything else in it preserved, so it was left alone. The `missing` row from
  `precommit.checks` then says to add the entry by hand instead of naming an install
  that would refuse.

### Changed

- `Hook.render` always writes `stages`, including `stages: [pre-commit]`. A hook at
  the default stage used to take the config's `default_stages`, or every stage when
  that was unset. Only newly added entries change; existing ones are left as they are.

### Fixed

- `precommit.wire` no longer breaks a valid config. It appended a block at a fixed
  indent, which failed pre-commit's validation for `repos: []`, a key after `repos`,
  an unindented list, and the output of `pre-commit sample-config`. It now places the
  block from YAML node positions and checks the result before writing.
- A hook entry is now found however it is written. A quoted id, a trailing comment, or
  `id` not being the first key used to read as missing and added a duplicate entry.
- The mode-switch resync matches an `entry` line at any indent.
- `Hook` args that YAML would misread now reach the entry intact. A value holding ` #`
  used to drop out of the command unnoticed, and one holding `: ` made `wire` report
  the consumer's config as `unsupported`. The entry and id stay bare otherwise.
- The `missing` row from `precommit.checks` no longer says to run install for a config
  that is a symlink, a directory, or not UTF-8, since install will not edit one.
- `precommit.wire` keeps a config's CRLF line endings instead of rewriting the file
  with LF.

## [0.6.1] - 2026-10-31

### Changed

- `install --check` and the generated stub no longer recommend `--force` for what
  a plain `install` fixes. `repair:` now prints the plain command, and a new
  `overwrite:` line prints the `--force` form only for a foreign file or a drifted
  line, naming what it would replace. A mode holding a foreign file gets no
  `repair:`, since a plain install there refuses. Every stub reads `drifted` once a
  host picks this up, and a bare `install` refreshes it.
- A host's `after_install` hook now usually sees `force=False` during a repair, since
  the advice no longer adds the flag.
- The `--force` help and the README now say it also rewrites drifted lines.

## [0.6.0] - 2026-10-31

### Added

- Codex harness (`CODEX`) and the default `HARNESSES` tuple. Skills install
  under `.agents/skills/<name>/SKILL.md` alongside Claude Code's stubs,
  globally or locally. Codex loads both copies, so leftover local stubs are
  reported as stale under a resolved global install.
- `permissions --codex` prints a paste-ready execution-policy fragment for
  the selected automation level. `codex_rules` and `render_codex_rules`
  translate prefix-form Bash rules and report the rest, exact
  rules and shell syntax included, as comments. Applying
  Codex rules is refused; the command names the file to paste into.
- `Host.legacy_stamps` lets a host declare the stamp lines it wrote before it
  adopted pkgskills. A matching file reads `drifted` instead of `foreign`, so a
  bare `install` upgrades it without `--force`, edits included, and it can be
  removed as a stale local copy or at a previous name. The field is optional,
  so no host changes behavior until it declares a pattern.

### Changed

- A dispatcher stub lists its subcommands in a table with a Version column, in
  place of the bulleted list. The version is each source's own `metadata.version`,
  and a source that declares none gets an empty cell, never the host's release.
  It is body text, so bumping a source's version drifts the stub. Every dispatcher
  stub reads `drifted` once a host picks this up, and a bare `install` refreshes it.
- The provenance stamp moved from an HTML comment into the frontmatter, as five
  quoted keys under `metadata`: `pkgskills-host`, `pkgskills-host-version`,
  `pkgskills-version`, `pkgskills-mode`, and `pkgskills-note`, a fixed warning that
  `install` overwrites edits. Rules and agents carry them too, and
  one whose source has no frontmatter gains a block. `pkgskills` no longer writes
  the comment, and the regenerate command is no longer in the file, except that a
  stub's body still prints it. Host maintainers: comment-stamped files read
  `drifted` and keep refreshing on a bare `install`, with no `--force`, so say that
  in the changelog of the first release that pins this version. An older
  `pkgskills` does not recognize the new stamp, so a downgrade needs `--force` once.
- The `pkgskills-` prefix under `metadata` is reserved. A single-source skill, rule,
  or agent source declaring such a key fails `assert_spec_conformant`
  (`metadata-key-reserved`) and cannot be rendered. `SkillSpec.check_host` now also
  reads rule and agent sources, for whether they can take the stamp, and installing
  one whose frontmatter cannot take it now fails rather than writing the file. A
  block the keys cannot join without changing what it says, such as an aliased
  `metadata`, fails the same check (`stamp-cannot-join`).
- A skill source with a value YAML cannot resolve, such as an impossible date, now
  reports `frontmatter-invalid` rather than raising `ValueError`.
- A `Host.legacy_stamps` pattern is rejected when it matches the HTML comment form
  or a line of the stamp's map. The error now reads `matches pkgskills' own stamp`.
- A line that begins like a current stamp and goes on to say something else no
  longer counts as one. The comment form has to match its whole line.
- `Host.harness` is replaced by `Host.harnesses`, defaulting to
  `(CLAUDE_CODE, CODEX)`, with no compatibility alias. `harnesses_for(kind)`
  selects supported targets in declared order; validation rejects empty or
  duplicate harness names and artifacts no declared harness supports. Host
  maintainers: a machine installed before this release has no Codex stubs, so
  `install --check` reads `missing` until a bare `install` writes them. A host
  that targets only Claude Code sets `harnesses=(CLAUDE_CODE,)`.
- `artifact_path` and `previous_paths` require an explicit `harness` argument.
  The per-location helpers `check_artifact`, `write_artifact`, and
  `stale_local` also require it. `find_repo_root` accepts a sequence of
  `harnesses` instead of one `harness` and recognizes any config directory.
- `Check.harness` identifies the harness for each verdict.
  `skill_stub_paths` returns `(skill, mode, harness, path)` tuples.
- The host guide now says how a host's own commands should find the repository
  root (`find_repo_root(harnesses=HOST.harnesses)`), and how to refuse to write
  outside a repository, since the walk can return a directory outside one.
- The docs now say that a dispatcher stub's `metadata` holds only the stamp, and
  that a bare `1.0.0` passes the check while a bare `1.0` does not.
- The docs now agree about flat sources: they install, but
  `assert_spec_conformant` fails them. A host that keeps them filters
  `Host.check_spec()` by rule.

### Removed

- `pkgskills.stamp.PREFIX`, the opening of the comment stamp, with no alias. Code
  that imports it fails with `ImportError` on this release, and a pattern built
  from it would not match the new stamp anyway.

### Fixed

- `find_repo_root` no longer stops at `~/.claude` or `~/.codex`, which made
  `$HOME` the root of every directory under it. From such a directory, a healthy
  global install failed `install --check`, and the repair it printed,
  `install --local --force`, overwrote the global stubs with ones that told every
  repository to run `uv run <cli>`. A directory under home now resolves as any
  other directory does. `~/.git` still marks a root. An install clobbered this way
  reads `drifted` in a flagless `install --check`, and the global install it prints
  as the repair restores it.
- Where the root really is `$HOME`, local and global paths now count as one global
  location. A flagless check judges each file once, `--local` is refused for
  `install` and `install --check`, and `pkgskills.install` raises `ValueError`. A
  local-only host is exempt.
- A global install under a symlinked `$HOME` holding `.git` no longer deletes the
  stubs it just wrote. The guard compared a resolved root with an unresolved home,
  so it took each new file for a leftover local copy.

## [0.5.1] - 2026-09-12

### Fixed

- `Hook.pass_filenames` now defaults to `True`, pre-commit's own default, as
  the docstring already implied. It defaulted to `False`, so a file-scoped
  hook such as a `validate` command that takes paths rendered
  `pass_filenames: false`, wired and reported `active` without complaint, and
  then failed on the consumer's first commit for want of arguments. A
  whole-repo hook that takes no paths, such as an `always_run` index hook at
  `post-merge`, now sets `pass_filenames=False` explicitly; the README example
  does.

## [0.5.0] - 2026-09-12

### Changed

- Frontmatter is parsed with PyYAML instead of a hand-rolled line scanner, so
  block scalars, flow mappings, quoted keys, and every other YAML form the
  spec allows are read the way the harness reads them. `pyyaml` is now a
  runtime dependency rather than a development one.
- The metadata check resolves scalar types the way YAML does: an unquoted
  `version: 1.0` is reported as a float, a `0xff` or `2026-01-01` value as a
  non-string, and a non-string key by its own rule. Generated stub fields
  are quoted so they round-trip, and are validated like source frontmatter.
- `install_command` and `check_command` emit `--global` when the mode is
  global and the host's default mode is not.

### Removed

- `find_block`, `Block`, and `strip_comment` from `pkgskills.frontmatter`,
  and `SkillSpec.check_metadata` and `SkillSpec.check_metadata_block`. They
  served the line-oriented parser the YAML rewrite replaced and had no
  remaining callers; `SkillSpec.check_parsed` covers the metadata check.

### Fixed

- `Line.text` now collapses whitespace in `value` the way a line read back
  from the file is, so a value declared with padded or doubled spaces no
  longer reports `drifted` on every check. A `Line.path` with a `..` segment
  is rejected at construction alongside an absolute one.

## [0.4.0] - 2026-09-11

### Added

- `pkgskills.precommit`: `Hook` declares a pre-commit hook, `wire(report,
  hooks)` appends the missing ones to `.pre-commit-config.yaml` and registers
  each stage with `pre-commit install --hook-type`, and `checks(host, root,
  mode, hooks)` returns one non-gating `ExtraCheck` row per hook (`active`,
  `unregistered`, `missing`, `no_git_repo`, `blocked`) with a note naming the
  fix. The `entry` is derived from the host's invocation, an entry naming the
  other mode is resynced only on a genuine mode switch, a customized entry is
  left alone, an empty config is seeded with `repos:`, and an unreadable
  config is never rewritten. Presence is judged by the `- id:` line, `name`
  and `files` are quoted for YAML, and the clone is consulted once per call.
  `add_dependency` runs `uv add --dev pre-commit` as a separate, opt-in step.
- `Line(path, key, value)` on `Host.lines`: one line the host needs in a
  repository file it does not own, such as a `merge=union` attribute for a
  generated index. `install` appends it when missing and rewrites a drifted
  one only under `--force`; `install --check` reports `ok`, `drifted`,
  `missing`, or `unreadable` under the file's path, and `unreadable` is its
  own status because no install repairs it. Lines are written in the
  repository whatever the mode, and are neither stamped nor artifacts.
- `previous_names` on `Skill`, `Rule`, and `Agent`. At each old name,
  `install` removes the file the host's stamp proves is its own and reports
  an unstamped one without touching it; `install --check` reports a stamped
  leftover as `stale`. A previous name that another artifact of the kind still
  installs under is rejected at construction.
- `InstallReport.previous`, the mode an install resolved to before this one
  wrote, plus `lines`, `renamed`, and `leftover` recording what the install
  did about declared lines and previous names. All additive with empty
  defaults; no existing host breaks.

## [0.3.0] - 2026-09-11

### Fixed

- A file carrying a stamp that names the host itself but that `pkgskills` did
  not write — one from a release predating adoption, or one `pkgskills` wrote
  that something later mangled — no longer reports the nonsensical
  `generated by <dist>, not <dist>`. It is still `foreign` and `--force` is
  still the remedy, but the reason now claims only what the stamp still
  records. A stamp from a *different* distribution reports the same message as
  before.

### Changed

- `InstallReport` carries a `force` field, so an `after_install` hook can see
  whether the user consented to overwriting. Additive, with a `False` default:
  no existing host breaks, and a hook that only creates files may ignore it. A
  hook that edits a file in place should honor it.
- `<cli> skill` with no name on a host shipping several bodies now lists them
  instead of erroring; `--list` stays the explicit form and a single-body host
  still prints its body. This replaces an error with output, so no host
  breaks. A host shipping no skill bodies at all still errors.
- `metadata.version` in a skill stub is now the **skill's own** version,
  declared by the source and passed through verbatim. It is no longer the host
  release: the key stays present with a different meaning, so a host that greps
  stubs for the release marker now gets a wrong answer rather than a missing
  one — read the release from the stamp, which is unchanged and still names the
  host distribution, its release, the `pkgskills` release, and the mode.
- A source may now declare `metadata.version` (and any other `metadata` key)
  freely; `pkgskills` writes no metadata keys, so nothing collides. A source
  that declares no `metadata` gets none — there is no fallback to the host
  release.

### Removed

- `metadata.pkgskills-version` is no longer written into a stub's frontmatter.
- `pkgskills.rendering.with_metadata` and `pkgskills.stamp.metadata_lines` /
  `METADATA_KEYS`, along with the metadata half of `mask_versions` — a
  source-owned version should drift when it changes, so there is nothing left
  to mask. Every existing stub reports drift once; reinstall it with `--force`.

## [0.2.0] - 2026-09-11

### Changed

- Renamed the package from `mli` to `pkgskills`, since PyPI refuses `mli` as
  too similar to an existing project. The distribution, the import package, the
  console script, the `pkgskills.hosts` entry-point group, and the
  `pkgskills_sandbox` fixture all carry the new name.
- The stamp now reads `via pkgskills X` and skill stubs carry
  `metadata.pkgskills-version`, so every stub installed under the old name
  reports drift once; reinstall it with `--force`.

### Fixed

- `Host.permissions` defaults through a factory, so importing the package no
  longer fails on Python 3.11-3.13 with a mutable-default dataclass error.

## [0.1.0] - 2026-09-09

### Added

- `Host` declaration: distribution name, CLI name, prompt package, and the
  skills, rules, agents, and reference documents a package ships, with an
  `after_install` hook.
- `register(app, host)` mounts the shared grammar on a host's typer app:
  `skill`, `install`, and, when declared, `doc`, `rule` and `agent`.
- `Doc` declares a reference document a skill body loads mid-step. It is
  printed by `<cli> doc <name>` — the same render a skill body gets — and is
  never installed, stamped, or checked, so it sits on `Host.docs` rather than
  in `Host.artifacts`. Names may contain `/` for namespacing, and a source
  that does not exist is rejected at construction.
- `printing_mode(host, root)` and `installed_mode(host, root)` are exported,
  so a host with a print command of its own resolves `{cli}` the way `skill`
  and `doc` do.
- `Host.render_cli` is the default for every artifact and doc that leaves its
  own `render_cli` unset, for a host whose every body uses the placeholder. An
  explicit flag on a declaration still wins.
- Skills install as print-on-demand stubs, each naming the body it prints
  (`<cli> skill <name>`); a multi-source skill becomes a dispatcher whose
  subcommands are the source names, while a single-source skill is addressed
  by the skill's own name, whatever its source file is called. Rules and
  agents install as stamped copies.
- Global (`~/.claude/`) and local (repository) install modes, with the
  repository root found by walking up to `.git` or `.claude/`.
- `Host.modes` declares which install modes a host supports, in preference
  order; the first is used by a flagless `install` and by `{cli}` rendering
  before anything is installed. A host bound to one repository declares
  `modes=("local",)`: `--global` is then refused by name, `mli.install` refuses
  it too, and the stale-local and shadowed-stub checks are skipped. `install`
  takes `--local/--global` rather than only `--local`.
- Skill stubs declare the host and `mli` versions as frontmatter `metadata`
  (`version`, `mli-version`), the field the [Agent Skills
  specification](https://agentskills.io/specification#frontmatter-required)
  reserves for client properties; `docs/frontmatter.md` covers the shape.
- One stamp format naming the host version, the `mli` version, the mode, and
  the regenerate command; `install --check` masks every version and reports
  `ok`, `drifted`, `missing`, or `foreign` with a reason per file.
- Foreign files (unstamped, another package's stamp, symlinks, directories,
  undecodable bytes) are never replaced without `--force`, and every target
  is guarded before the first write.
- `{cli}` placeholder rendering per mode for artifacts and docs that opt in.
- `mli hosts` and `mli check` over the `mli.hosts` entry-point group.
- `mli.testing.sandbox` and `mli.testing.wheel_files` for host test suites.
- `mli.testing.prompt_commands(host)` and
  `mli.testing.assert_prompt_commands(host, app)` check that every `{cli} ...`
  mention in a host's skills, docs, rules, and agents names a command the typer
  app really has, and that the argument to `skill`, `doc`, `rule`, or `agent`
  names something the host declares. Mentions count only where they are written
  as code, so prose about the placeholder is not read as a command.
- Claude Code as the first harness adapter, with the layout kept in one
  `Harness` value.
- A shared `permissions` command, mounted when a host declares
  `Host.permissions`: an escalating, superset ladder of automation levels
  (`none`/`assist`/`confirm`/`full`, or `0`-`3`) where the host supplies only
  its own per-level increments and `mli` derives the grant for calling the CLI
  from the host's invocation. Prints a paste-ready block by default; `--apply`
  merges additively into `.claude/settings.local.json` (or
  `~/.claude/settings.json` with `--global`), never downgrading a rule already
  on `deny` or `ask`.
- `Host.extra_checks`, the read-side counterpart to `after_install`: a host
  returns `ExtraCheck(label, status, gates, note)` rows for per-clone state
  `mli` cannot derive (a registered pre-commit hook, say), they print in the
  shared `install --check` table, and only the rows that say they gate fold
  into the exit code — so a host with extra state keeps the shared table
  instead of writing its own `install` command.
- `mli.run` (and `mli.LOCATION_ENV`): a subprocess helper pinned to an explicit
  repo root with git's location variables (`GIT_DIR` and friends) stripped, so
  a host's `after_install` hook cannot have its shell-outs redirected at another
  repository by an inherited environment variable.
- Skill sources may be stored in the Agent Skills spec's own layout — a
  directory named for the skill, holding its `SKILL.md` and its `references/` —
  so a host's `prompts/` tree passes a skills linter as it stands. A source
  named exactly `SKILL.md` takes its name from its parent directory; any other
  file keeps naming itself by its stem, so flat sources are unchanged and the
  two layouts may be mixed. A `Doc`'s name and source stay independent, which
  is what lets a namespaced doc (`add/fields`) be sourced from inside the
  skill that owns it (`skills/add/references/fields.md`). See
  [docs/source-layout.md](docs/source-layout.md).
- `Skill.name` is validated against the spec's `name` grammar at construction:
  1-64 characters of `a-z`, `0-9`, and hyphens, with no leading, trailing, or
  consecutive hyphen. `Doc.name` is deliberately exempt, since a doc is never
  installed as a skill and may namespace itself with `/`.
- `mli.spec` holds the Agent Skills specification as data — `SkillSpec` carries
  the entry filename, the optional directories, every frontmatter field with
  its length limit, and the `name` grammar; `SPEC` is the shipped instance.
  A departure is a `Violation` naming the rule it breaks and the fix for it,
  and failures raise `SpecError` (a `ValueError`) carrying them as data rather
  than only as a message.
- `Host.check_spec()` returns every violation across a host's skills, and
  `mli.testing.assert_spec_conformant(host)` is the one-line form for a host's
  own test suite — the counterpart to `assert_prompt_commands`. All violations
  are reported at once, grouped by file. Construction still checks only the
  declared names, so declaring a host does not walk its prompt package.
- The spec check covers `metadata`, which the spec defines as a map from string
  keys to string values: a scalar or sequence where a mapping belongs, a nested
  mapping under a key, and — the one that bites — a value YAML resolves to
  something other than a string (`version: 1.0` is a float, `retries: 3` an
  integer, `enabled: true` a boolean). The fix names the quoted form.
- `mli.frontmatter.find_block(raw, key)` returns the raw indented block a
  frontmatter key opens, as a `Block` with the inline value and per-line
  `entries()`. It backs both the `metadata` spec check and the version-key
  splice in `with_metadata`, which previously walked the raw lines itself and
  stopped at the first blank line inside the mapping. It reads a key declared
  twice as YAML does — last one wins, matching `parse_fields` — and treats a
  trailing `# comment` as a comment rather than as part of the value, so a
  commented scalar is judged by what YAML would resolve it to.

### Changed

- `install --check` reports a new `stale` status and gates on it: a per-repo
  copy of a kind the harness loads from *both* bases (rules and agents under
  Claude Code) is drift once a resolved global install serves the repo,
  whatever its content says — it is an extra file live in context, so the
  verdict outranks both `ok` and `drifted` and the remedy printed is `remove:`,
  never a reinstall that would recreate the file. Skills
  are unaffected, since a global skill shadows the local stub rather than
  loading alongside it, and a global copy is never flagged during a local
  install.
- `Harness` declares that discipline per kind (`shadowed_kinds`, with
  `shadows()` / `both_load()`), so it is a property of the harness rather than
  something hardcoded at the call site.
- `installed_mode` falls back to a host's other artifacts when it ships no
  skills, instead of always answering `None`.

### Deprecated

### Removed

### Fixed

### Security

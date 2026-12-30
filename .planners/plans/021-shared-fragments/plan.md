---
id: 21
slug: shared-fragments
status: done
branch: feature/021-shared-fragments
created: 2026-12-16T08:30:41-08:00
concluded: 2026-12-29T16:54:21-08:00
pr: https://github.com/gitronald/pkgskills/pull/51
---

# Compose prompt bodies from shared fragments

## Plan

### Goal

Let a host write a passage once and have it injected into every prompt that
needs it, so the printed body is complete without an extra call. Today a host
that wants two skills to share text has one tool for it: make the text a `Doc`
and have each skill say "run `{cli} doc <name>` and follow it". That suits
material a step needs only sometimes, and keeps the skill short for the runs
that do not. It suits required steps poorly. When several skills of one
dispatcher share short steps that every run must take, a doc costs a call per
step mid-run, and a step the model skips is lost without a trace.

### Inject or point

The two are complements, and the README should say when to use each:

| | Shared fragment (this plan) | Doc (today) |
|---|---|---|
| Arrives | in the printed body, always | when the model runs `{cli} doc` |
| Suits | short, required, shared by several prompts | long, conditional, or loaded by a subagent |
| Cost | longer body every run | a call, and a step that can be skipped |

### What is there today

- `Host.read(source)` is the one place a bundled prompt is read
- `skill_body` and `doc_body` render through `render_prompt` (frontmatter
  stripped, `{cli}` substituted); `render_copy` does the same for rules and
  agents, and its output is what `install` writes and `install --check` compares
- Stubs carry frontmatter only, so they never contain a body
- `pkgskills.testing` has `assert_spec_conformant` and `assert_prompt_commands`
  for a host's own test suite

### Design

- **Directive**: a whole line `{{include <path>}}`, path relative to the host's
  `prompts` package. A line is replaced by the fragment's text, trailing
  newlines trimmed. Inline use mid-sentence is not supported
- **Where it expands**: in the body, before `{cli}` substitution, so a fragment
  can use `{cli}` and renders the same as the prompt that includes it. One
  function, called from `skill_body`, `doc_body`, and `render_copy`, so printed
  skills, docs, rules, and agents compose the same way. Frontmatter is never
  expanded
- **Drift**: a copy (rule, agent) is rendered with its fragments, so editing a
  fragment makes an installed copy read `drifted` until the next install. That
  is correct and needs no new verdict. Stubs are unaffected
- **Errors**: a missing fragment, a path outside `prompts`, or a token that
  looks like a directive but does not match the line pattern (indented, inline)
  raises at render time. A body never prints with a raw `{{include` in it
- **Fragments**: plain markdown with no frontmatter (refused if present). They
  live outside any skill directory, e.g. `prompts/shared/`, so the spec check
  does not read them as skills and they are not one skill's `references/`
- **Testing helper**: `assert_includes_resolve(host)` in `pkgskills.testing`
  renders every declared body and fails on any error above, so a host's CI
  catches a broken include before a model sees it

### Decisions to settle in step 1

1. **Opt-in or always on.** A host flag (`Host.includes: bool`, like
   `render_cli`) protects any existing body that happens to contain the
   literal text. Always-on is simpler. Check the current hosts' bodies for the
   literal string before choosing
2. **Nesting.** One level (a fragment cannot include) or recursive with cycle
   detection. One level is the expected answer until a host needs more
3. **Syntax.** `{{include path}}` against an HTML comment form
   (`<!-- include: path -->`) that renders invisibly where the source is
   viewed as markdown

### Approach

1. Settle decisions 1-3
2. Add the expansion function to `rendering.py` and call it from the three
   renderers. Unit tests: a fragment injected, `{cli}` inside a fragment, each
   error, a copy drifting when its fragment changes
3. Add `assert_includes_resolve` to `pkgskills.testing`, with tests
4. README: a "Shared fragments" section with the inject-or-point table;
   `docs/source-layout.md`: where fragments live
5. CHANGELOG `[Unreleased]` entry; release as a minor version through stanza
6. Run `ruff check`, `ruff format --check`, `pyrefly check`, and `uv run pytest`

### Out of scope

- Moving any existing host from docs to fragments. Each host decides that in
  its own repository once a release ships this
- Parameterized fragments or any templating beyond whole-file inclusion

### Risks

- A fragment edit changes every prompt that includes it, out of sight of the
  file being edited. The testing helper catches breakage, not a change in
  meaning; the README should say to grep for a fragment's users before editing

## Log

- **2026-12-29T14:08:42-08:00** — Activated.
  - Branch: `feature/021-shared-fragments`
  - Base: `dev` at `7a4d4cd`
  - Worktree: `.worktrees/021-shared-fragments`
  - PR: pending
- **2026-12-29T14:11:51-08:00** — Settled step 1. (1) Always on, with no host flag: a search of the current hosts' prompts found no body holding the literal text. (2) One level: a fragment with an include of its own is refused. (3) The `{{include <path>}}` form, which a downstream host has used before. Errors are `SpecError`, so every broken include in a body is reported at once with its file and line, and the printing commands exit 1 with that report instead of a traceback. A spaced `{{ include path }}` is refused too, since it would otherwise print raw. Beyond the plan: `prompt_commands` and `assert_prompt_commands` now read included fragments, because a command moved from a doc into a fragment would otherwise stop being checked.
- **2026-12-29T14:11:59-08:00** — PR opened: https://github.com/gitronald/pkgskills/pull/51
- **2026-12-29T14:13:22-08:00** — Implemented: 3 commits ahead of `dev`.
- **2026-12-29T16:54:46-08:00** — Review follow-up at medium level on PR #51: 7 findings, 5 fixed with regression tests, 2 left.
  - Fixed: `install` wrote the skill stubs before a broken include in a rule or agent raised, and a named local `uninstall` removed files before it did. Both now render everything first and refuse with the tree as it was, and the uninstall dry run refuses too.
  - Fixed: `install`, `install --check`, and `uninstall` print the reason and exit 1 where they printed a traceback.
  - Fixed: `prompt_commands` read includes the renderer refuses, and includes in frontmatter. It now uses the renderer's own check. A fragment that is also a doc is listed once.
  - No change: an unrelated token such as `{{included_files}}` is refused as a malformed include, as planned and as the changelog says. The path check that repeats one line of `host.py` stays.
  - Checks: ruff check, ruff format, pyrefly, and 704 tests pass.
  - Not done here: the minor release in step 5 of the approach. The changelog entry is under `[Unreleased]`.

## Retrospective

- The design held: one expansion function called from the three renderers, always on and one level deep, with no host flag needed
- The plan treated a broken include as a printing problem. A rule or agent is also rendered by `install`, `install --check`, and `uninstall`, and those paths had partial writes and tracebacks until the review. A new error raised at render time needs every caller of `render` traced, not only the ones that print
- Rendering everything before the first write also covers an older case: a rule or agent whose frontmatter cannot take the stamp no longer stops an install halfway
- The testing helper first had its own, looser reading of an include. Sharing the renderer's check removed the difference; a helper that checks a behavior should call the code that has it
- The minor release is still to be cut, and hosts can move text from docs to fragments only after it

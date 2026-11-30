# Steve's Rubber Duck 🦆🦆🦆

[![Tests workflow status][tests-badge]][tests-workflow]

![A chaotic cardboard code-review war room staffed by rubber ducks][duck-war-room]

> **Your Cardboard Engineer 📦👷🦆** — a read-only second opinion from a
> separate capable AI before your plan or code waddles into production.

Steve's Rubber Duck is a shared agent skill that routes plans and completed
changes to Claude, Codex, GitHub Copilot, or Google Antigravity (`agy`). It
prefers a different model family, falls back through operational tools, and
finally asks a fresh instance of the caller when no independent family is
available. 🦆🔀🧠

The design follows the high-signal behavior of [GitHub Copilot's Rubber Duck
agent][github-rubber-duck], while making the pattern available across multiple
agent CLIs.

## Why? 🤔🦆

Because this:

![An overconfident duck presents a perfect plan before the second-model duck squad arrives][plan-review-meme]

...often prevents this:

![A duck celebrates passing tests before another duck finds a bug in the diff][code-review-meme]

## What the duck reviews 🔍🦆

- `🦆📋` Completed non-trivial plans before presentation or implementation.
- `🦆🔍` Final scoped code changes after validation.
- `🦆📣` Text about to be published as the user (PR descriptions, comments,
  ticket updates), checked for claims that are wrong or out of date.
- `🚨🦆` Blocking correctness, security, compatibility, or data-loss risks.
- `⚠️🦆` Concrete non-blocking quality and maintainability issues.
- `💡🦆` Optional improvements with a practical benefit.
- `✅🦆 QUACKS GOOD` when there are no substantive findings.

Cosmetic style, naming preferences, grammar nits, and generic best-practice
lectures stay out of the pond. 🌊🚫

## Routing order 🔀🦆

1. An authenticated direct CLI from a different model family.
2. Copilot's native Rubber Duck agent using an explicitly complementary model.
3. A fresh isolated session from the caller's own CLI.
4. A clearly disclosed in-session self-critique when every route fails. `🫠🦆`

### Panels 🦆🦆

`--reviewers N` (or `all`, or `RUBBER_DUCK_REVIEWERS=N`) asks for several
independent reviews of the same packet, one per model family other than the
caller's. The default is 1, which keeps the order above. Each family's slot
tries that family's own CLI, then Copilot with a named model of that family, and
the slots run in parallel. A slot that cannot be filled is reported in the
`Panel:` line rather than filled with a same-family review. When an unknown
caller has a spare family, it takes over a dead slot. If every slot fails, a
fresh session of the caller runs and is disclosed as a fallback.

`--panel-tools codex,copilot` (or `RUBBER_DUCK_PANEL_TOOLS`) limits which CLIs
a panel may use. It filters each slot's routes and keeps their order, so a
family that only an excluded tool can serve drops out and the `Panel:` line
shows the smaller panel. The fresh-session fallback is not a panel member and
ignores the list.

Not every subscription covers every model. Plan, quota, and premium-request
errors step down to the next model on the same tool, and each step-down is
listed as `↘️🦆`. Throttling (`429`, rate limits) and authentication failures
skip the tool, because another model would fail the same way.

Installed does not automatically mean operational: Claude and Codex use their
stable authentication checks, while Copilot and AGY are verified by the actual
bounded review call.

## Usage 🚀🦆

The skill normally invokes the router for you. To inspect available routes
without spending a model call:

```bash
python3 scripts/steves_rubber_duck.py --check
python3 scripts/steves_rubber_duck.py --check --format json
python3 scripts/steves_rubber_duck.py --list-models
```

To review a plan explicitly:

```bash
printf '%s' "$PLAN" | python3 scripts/steves_rubber_duck.py \
  --caller codex \
  --caller-family openai \
  --kind plan \
  --tier auto
```

To review a validated diff with a forced reviewer:

```bash
git diff --no-ext-diff | python3 scripts/steves_rubber_duck.py \
  --caller claude \
  --caller-family anthropic \
  --kind code \
  --reviewer codex \
  --tier high
```

Use `--format json` for automation. Human output is deliberately duck-heavy;
JSON field names remain conventional and stable. 🦆🤝🤖

### Exit codes 🚦🦆

Scripts and CI can branch on the exit status. The names are `ExitCode` in
`scripts/rubber_duck/constants.py`.

| Code | Name | Meaning |
| --- | --- | --- |
| 0 | `OK` | A review ran, or `--check` / `--list-models` reported. A panel counts as `OK` if at least one reviewer or the fallback replied. |
| 2 | `USAGE` | Bad arguments or an unusable packet: a missing `--caller` or `--kind`, an empty or oversized packet, or invalid reviewer or panel settings. Nothing was sent to a model. |
| 4 | `UNAVAILABLE` | Every route failed, so no review came back. The failed attempts are printed. |
| 5 | `NESTED` | Refused because `RUBBER_DUCK_CHILD=1` is set: a duck may not call another duck. |

### Debug capture 📼🦆

`--capture` (or `RUBBER_DUCK_CAPTURE=1`) records every interaction, so you can
see exactly what the duck was asked and what each reviewer said. It is off by
default. The flag wins over the variable, so `--no-capture` switches off an
exported `RUBBER_DUCK_CAPTURE=1` for one run.

Captures go in exactly one of two places: the top level of the git repo being
reviewed, wherever inside it the duck ran, or your home directory when it ran
outside a repo. They never spread across the filesystem.

```text
<repo top level, or ~>/.steves-rubber-duck/
  .gitignore                        "*", so captures are never committed
  <change>/                         --change, else the git branch, detached-<sha>, or no-repo
    20261128T121530Z-plan/          one entry per run, UTC
      summary.md                    readable account: goal, repo, cwd, branch, commit, dirty, reviewers, failures
      call.json                     the same run, machine-readable: raw argv, exact timestamps, structured attempts
      packet.md                     the review packet exactly as received
      output.txt                    what the router printed (output.json with --format json)
      01-reviewer-codex-<model>.md  one file per reviewer that replied (fallback-… for a fresh session)
```

Every entry explains itself without its directory name: `summary.md` names the
working directory, the repo, the branch, the commit and whether the tree had
uncommitted changes, plus the packet's first line as its goal. A failed route
leaves no reviewer file; its error is listed in `summary.md` and in `call.json`
under `attempts`. A capture that cannot be written warns on stderr and never changes
the review's result. Packets can hold unpublished code, so the directory is
readable only by you; delete it when you are done debugging.

## Capability tiers 🧠🦆

`--tier auto` uses a capable medium model normally and promotes reviews to a
high-capability model for security, production infrastructure, destructive
operations, migrations, concurrency, public interfaces, architectural work,
or repeated uncertainty. The tier drives both the model choice and the
reasoning effort requested from it.

Model identifiers can be overridden without editing the skill:

```text
RUBBER_DUCK_<TOOL>_<FAMILY>_<TIER>_MODEL
RUBBER_DUCK_<TOOL>_<FAMILY>_<TIER>_EFFORT
RUBBER_DUCK_CODEX_MODEL
RUBBER_DUCK_MODELS_FILE
RUBBER_DUCK_REVIEWERS
RUBBER_DUCK_PANEL_TOOLS
RUBBER_DUCK_NO_DISCOVERY
RUBBER_DUCK_TIMEOUT_SECONDS
RUBBER_DUCK_CAPTURE
```

## Model catalog 📇🦆

Models live in [`data/models.json`][catalog], not in the router. Each
`(tool, family, tier)` holds a preference-ordered list, newest first, with older
models kept as fallbacks. Bumping a model is a JSON edit and a change to
`updated`; no code changes.

```bash
python3 scripts/steves_rubber_duck.py --list-models
python3 scripts/steves_rubber_duck.py --list-models --format json
```

Three conventions carry the design:

- `"id": null` means "pass no model flag and use the CLI's own default". Codex
  self-refreshes this way, as does Claude via its `opus` and `sonnet` aliases,
  so neither needs a catalog bump to stay current.
- `"efforts"` lists the reasoning-effort levels a model actually accepts. A tier
  picks the best level the model supports from `effort_preference`, so `high`
  becomes `xhigh` on a model that offers it and degrades to `high` on one that
  does not. Omit `"efforts"` when the levels are unknown: Codex and Copilot then
  fall back to sending the tier itself, and AGY sends nothing because it encodes
  effort in the model id, as in `gemini-3.1-pro-high`.
- `"discovery"` names a subcommand that lists models. Where a CLI has one, the
  catalog is filtered at runtime to what that CLI reports, cached for 24 hours.
  A failed or empty probe falls back to the catalog untouched, so a broken probe
  can never leave a route with nothing to try.

Only AGY currently supports discovery, via `agy models`; Copilot has no
non-interactive equivalent, so its entries are maintained by hand. When a model
is rejected as unknown or retired, the router tries the next model on the same
tool, up to six models per route; a route longer than that fails the tests
rather than silently dropping its tail. Any other failure, such as an authentication error, abandons the tool
immediately rather than repeating a failure a different model cannot fix.

`--check` warns when the catalog has not been touched in 90 days.

## Safety rails 🛟🦆

- Reviewer sessions run from an isolated temporary directory.
- Editing and shell tools are disabled where the CLI supports it. Claude runs
  with `--tools ""` and Copilot with an empty `--available-tools=` set. Codex has
  no single switch, so every tool feature the installed CLI lists (`shell_tool`,
  `unified_exec`, browser and computer use, apps, plugins, multi-agent and
  others) is disabled with `--disable`; a Codex whose `shell_tool` cannot be
  disabled is skipped rather than run with a shell.
- The reviewer receives only the packet supplied on standard input.
- `RUBBER_DUCK_CHILD=1` prevents recursive ducks summoning more ducks forever.
- The router writes no repository files or review history unless debug
  capture is switched on, and then only under a self-ignoring, owner-only
  `.steves-rubber-duck/` at the repo's top level or in your home directory.
- Provider CLIs may retain their normal local account or session caches.
- Review packets larger than 500 KB must be split by subsystem.

## Installation 🧰🦆

For a first-time installation, create one shared copy of the skill:

```bash
git clone https://github.com/mrsixw/steves-rubber-duck.git \
  "$HOME/.agents/skills/steves-rubber-duck"
```

Point Codex, Claude, and GitHub Copilot at that shared checkout:

```bash
for agent in codex claude copilot; do
  mkdir -p "$HOME/.$agent/skills"
  ln -s "$HOME/.agents/skills/steves-rubber-duck" \
    "$HOME/.$agent/skills/steves-rubber-duck"
done
```

AGY (Gemini Antigravity) expects a Markdown skill entry, so link its entry point
to the same checkout:

```bash
mkdir -p "$HOME/.gemini/antigravity-cli/skills"
ln -s "$HOME/.agents/skills/steves-rubber-duck/SKILL.md" \
  "$HOME/.gemini/antigravity-cli/skills/steves-rubber-duck.md"
```

This hidden path is intentional: `~/.agents/skills` is the shared, tool-neutral
home for personal skills, while the links provide compatibility without
installing four drifting copies. If the skill is already installed, skip the
bootstrap commands and update every integration with one command:

```bash
git -C "$HOME/.agents/skills/steves-rubber-duck" pull --ff-only
```

Check what you are running, and whether it has gone stale:

```bash
python3 scripts/steves_rubber_duck.py --version
python3 scripts/steves_rubber_duck.py --check
```

`--check` warns when the model catalog has not been refreshed in 90 days. That
matters because a stale catalog routes to models that may have been retired: the
duck still returns a review by falling back, but quietly and at lower capability.
Releases are tagged, so [the releases page][releases] shows what changed since
the version you have. 🏷️🦆

## Development 🧪🦆

The router uses only the Python standard library.

```bash
python3 -m unittest discover -s tests -v
python3 scripts/steves_rubber_duck.py --check --format json
python3 scripts/steves_rubber_duck.py --list-models --format json
```

The [Tests workflow][tests-workflow] runs the suite, plus a compile check and a
catalog validation, across the supported Python versions on pull requests and
pushes to `main`. It can also be started manually. 🦆✅

Pushes to `main` additionally tag a release and verify that the published tag
still runs. See [CONTRIBUTING.md][contributing] for the commit conventions that
drive the version number.

Licensed under the [MIT License][license].

![Steve's cardboard-engineer rubber duck mascot][cardboard-engineer]

---

[cardboard-engineer]: assets/cardboard-engineer-mascot.png
[catalog]: data/models.json
[contributing]: CONTRIBUTING.md
[code-review-meme]: assets/code-review-meme.png
[duck-war-room]: assets/duck-war-room.png
[github-rubber-duck]: https://docs.github.com/en/copilot/concepts/agents/copilot-cli/rubber-duck
[license]: LICENSE
[plan-review-meme]: assets/plan-review-meme.png
[releases]: https://github.com/mrsixw/steves-rubber-duck/releases
[tests-badge]: https://github.com/mrsixw/steves-rubber-duck/actions/workflows/tests.yml/badge.svg
[tests-workflow]: https://github.com/mrsixw/steves-rubber-duck/actions/workflows/tests.yml

# Reusable workflows and actions

Replace `REVISION` in the examples with the full hash of a commit on `main`.

| Name | What it does |
| --- | --- |
| [Git hooks](#git-hooks) | Runs the shared Git hooks and those of the project on a pull request |
| [Laws and documentation](#laws-and-documentation) | Checks the documentation and reports changes to laws, owner decisions and documents, and known vulnerabilities |
| [Commands](#commands) | The same checks for a commit or a terminal, and three more: markers, file length and changelog |
| [Renovate preset](#renovate-preset) | Updates the pins of this repository, the mise tools and the actions of a project |
| [Project checks](#project-checks) | Runs the project's `check` task within its time budget |
| [Tool setup](#project-checks) | Installs the project's mise tools and Vale packages |
| [Environment changes](#environment-changes) | Comments on changed variables in `mise.toml` |
| [Action durations](#action-durations) | Comments on steps that became slow |

## Git hooks

The workflow runs the global [hk](https://hk.jdx.dev) hooks of [the dotfiles](https://github.com/kvokka/dotfiles)
together with the hooks of the project. It takes the global ones from a pinned commit. A project
also works on a machine without them. Its whole workflow file:

```yaml
name: Git hooks
on:
  pull_request:
    types: [opened, ready_for_review]
jobs:
  hooks:
    uses: kvokka/gh-workflows/.github/workflows/git-hooks.yml@REVISION
```

To check pushes to the default branch as well, add `push` with that branch to `on`. Other events fail.

### Project files

- `hk.pkl` with its own steps alone. Put them in the top-level `steps`, so that `hk check` and a commit run the same
  ones. A step with the name of a global one replaces it. Without `hk.pkl` the global hooks run alone.
- `mise.toml` with hk and every program that these steps call, even if the
  [global layer](https://github.com/kvokka/dotfiles/blob/master/home/dot-config/mise/conf.d/hooks.toml) has it too. The
  version of the project replaces the global one.

```pkl
amends "hk:/Config.pkl"
import "hk:/Builtins.pkl"

steps {
  ["ruff"] = Builtins.ruff
}
```

If the steps need more than mise tools, pass the command that installs it. It runs in the project's mise environment
before the hooks and must leave the tracked files unchanged:

```yaml
    uses: kvokka/gh-workflows/.github/workflows/git-hooks.yml@REVISION
    with:
      prepare: npm ci
```

The dotfiles call the workflow too. They pass their own commit as `dotfiles`, so a pull request there tests the global
hooks that it changes. Without this input the workflow uses the pinned commit.

### What fails the job

- **Files:** the `pre-commit` hook runs in check mode on every tracked file and sees each one as staged. It fails on a failed
  step, on a changed file, and on a suggestion, warning or error in the output of a step that passed. It also fails on
  a step without a `check` command, since hk would skip it, and when no step ran.
- **Commit messages:** the `commit-msg` hook runs on each commit that the pull request or push adds.
- **History:** a Gitleaks run scans each of those commits, so it finds a secret that a later commit removes.

All three run even if one fails. The job shows annotations and a summary. A stage fails when it takes too long. Files get
eight minutes, messages one, and history two.

A tool that exits with zero on a warning has to show it as `warning: text` or `file:line:column: warning: text`.
For any other format, configure the tool to fail in the step.

The hooks run without the history of the project. Git shows them a repository without commits and every file as staged. Set `clean_git_env = true` on a step that needs the real one or creates its own.

## Laws and documentation

The workflow looks at the project it runs in and at nothing else. It doesn't need a secret:

```yaml
name: Laws and documentation
on:
  pull_request:
    types: [opened, ready_for_review]
permissions:
  contents: read
  pull-requests: write
jobs:
  laws-and-docs:
    uses: kvokka/gh-workflows/.github/workflows/laws-and-docs.yml@REVISION
```

- **`documentation`** runs [`check-docs --offline`](#commands) on the files of the pull request. The project needs a
  `.vale.ini`, and Python, Vale and Lychee in its `mise.toml`.
- **`vulnerabilities`** runs [`report-vulnerabilities`](#known-vulnerabilities) on the pull request. The job has no right to
  write and hands its result to the next one. It informs and never fails.
- **`report`** keeps one comment with the output of [`report-laws`](#the-report) and the vulnerabilities. A clean scan adds
  one line and never causes a comment by itself. A scan that couldn't run says so. The job can write comments, so it
  fetches the two commits into an empty repository and reads their files as data. It never checks out or runs anything of
  the pull request.

On a pull request from a fork or from Dependabot, GitHub doesn't let a workflow comment. The report then appears in the
summary of the run.

A project without a `.vale.ini` leaves the documentation out and keeps the rest:

```yaml
    uses: kvokka/gh-workflows/.github/workflows/laws-and-docs.yml@REVISION
    with:
      documentation: false
```

The run then has a job `no-documentation` with a notice. That job fails once the project has a `.vale.ini`, and without
this input a missing one fails the job `documentation`.

## Commands

One line in `mise.toml` installs the commands from a commit of this repository:

```toml
[tools]
"http:gh-workflows" = { version = "REVISION", url = "https://github.com/kvokka/gh-workflows/archive/{{ version }}.tar.gz", strip_components = 1, bin_path = "checks/bin" }
```

| Command | What it does | Needs |
| --- | --- | --- |
| `check-markers` | Finds markers of laws and owner decisions outside their permitted places | |
| `check-file-lines` | Finds source files that exceed the line limit | |
| `check-changelog` | Checks the layout of the changelog and its archives | |
| `check-docs` | Checks prose with Vale and links with Lychee | Vale, Lychee |
| `report-laws` | Prints what a branch changes in laws, owner decisions and documents | The program `yq` |
| `report-vulnerabilities` | Prints the known vulnerabilities of tools, actions and packages | `yq` |

Each prints its findings and exits with 1 on a violation or an error, and with 0 otherwise. A report has no violations. They need Python 3.15. Pin it in the `mise.toml` of the project together with the programs of the last column. `--help` lists the options of the last
three.

### Hook steps

Call the first three by name in `hk.pkl`. Each commit runs them on the staged files. In CI, the
[Git hooks](#git-hooks) workflow runs them on every file:

```pkl
amends "hk:/Config.pkl"

steps {
  ["markers"] { check = "check-markers" }
  ["file_lines"] { check = "check-file-lines {{files}}" }
  ["changelog"] { check = "check-changelog" }
}
```

- **`check-markers`** reads every file in the Git index. The settings list the paths where the crown may mark an owner
  decision and the scales a law.
- **`check-file-lines`** counts the lines of the source files you pass, or of every tracked one. It leaves out generated
  and vendored files. If a formatter in the same `hk.pkl` changes a file, hk runs this check after it.
- **`check-changelog`** checks that `CHANGELOG.md` holds the current major release and that `engineering/changelog_history`
  holds an archive for each earlier one. It passes in a project whose settings don't ask for a changelog.

### Documentation

Run `check-docs` in the root of the project. It checks every file that Git doesn't ignore, or the files you name, and
fails if it finds none. `--offline` leaves out links to the web. It runs the versions of Vale and Lychee that `mise.toml`
pins and reports a missing one. After five minutes it stops both. A timeout or an interruption keeps the findings so far.

Lychee skips a lockfile with a mark of its tool. The mark can stand in the first comment, as in `mise.lock` and
`Cargo.lock`. For a lockfile without comments, set `linguist-generated` in `.gitattributes`.

### The report

`report-laws` compares the working tree with the commit where the branch left the default branch:

```sh
report-laws
report-laws --base main --head HEAD
```

It prints the Markdown that the [workflow](#laws-and-documentation) posts as a comment. Uncommitted changes appear in the
local output alone. The sections:

- **Law sizes:** the characters of law text that each preset of this repository loads. The table compares both revisions. If a
  preset builds on one from elsewhere, the report counts the part from here and says so.
- **Instruction moves:** sentences that left one law or `AGENTS.md` and appear in another, with a warning if more readers
  get them.
- **Documentation:** links to the changed pages, grouped by the `scope` in their header.
- **Owner decisions, laws and presets:** a diff of each changed section.

It never looks for laws or presets outside the repository. A project without laws gets the list of changed pages.

### Known vulnerabilities

`report-vulnerabilities` looks up what the repository pins, with programs that the project already has:

- **Tools**, by `mise audit`, in each configuration of mise, also in a folder such as `home/dot-config/mise`. A `mise.lock` beside it gives
  the installed version of a short one.
- **Actions**, by `mise audit` too, in the workflows and in each `action.yml`. A commit hash needs its release in the comment, as in
  `# v7.0.1`.
- **Packages** in `bun.lock` by `bun audit` and in `package-lock.json` by `npm audit`, in the versions of Bun and Node that
  the project pins in a configuration of mise. The report lists every other lockfile as not scanned. [Renovate](#renovate-preset) looks up the direct packages there.

It reads these files as data. It never loads the configuration of the project. Bun and npm get a copy of the lockfile and
nothing else. Tools that a machine has from elsewhere don't count.

For each finding the report says whether an update helps, and folds the ones without a fix. It lists what no source
covers. If a file or a source gave no answer, it calls the scan incomplete and the command exits with 1. With findings
alone, it exits with 0.

### Settings

Put the settings in `.engineering-principles.toml` in the root of the project. The hooks read the staged version and the
report both revisions. Without the file the commands use [the defaults](checks/defaults.toml). Write what differs:

```toml
changelog = true
decisions = ["docs/", "AGENTS.md#Owner decisions"]
laws = ["engineering/laws/", "handbook/laws/"]
presets = ["config/presets.toml", "engineering/presets.toml"]

[sourceFiles]
maxLines = 600
extensions = ["py", "mjs"]
ignore = ["/api/clients/**"]
```

A path in `decisions` or `laws` that ends with a slash covers the `.md` files below it except `README.md` and `AGENTS.md`.
A heading after `#` limits the permission to that section. `presets` lists the files that say which groups of laws a preset
loads. A later file can extend a preset of an earlier one. `ignore` takes
[Git ignore patterns](https://git-scm.com/docs/gitignore#_pattern_format) and adds to the defaults. Every other key
replaces its default. Other tools can keep settings in the same file. The commands skip a key they don't know outside `sourceFiles`.

## Renovate preset

One line in `renovate.json` takes the shared rules from the [preset](default.json) on `main`. Add the project's own rules
below it:

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": ["github>kvokka/gh-workflows"]
}
```

- **Schedule:** pull requests arrive on Sundays and in the last week of December.
- **This repository:** one pull request updates the commit in the workflows and in `mise.toml`. Write `# main` behind the
  commit in a workflow, or Renovate skips it. Renovate can't update the checksum of the commands in `mise.lock`. Run
  `mise lock http:gh-workflows` on its branch and leave the hash in the lockfile to that command. After an edit by hand
  it keeps the old checksum.
- **Tools:** a short version such as `1.7` stays short.
- **Vulnerabilities:** the preset turns on the lookup in the [Open Source Vulnerabilities database](https://osv.dev). It
  covers packages from registries such as npm and PyPI. The lookup skips `latest`, short versions and every tool that
  mise installs from GitHub releases. For actions, Renovate reads the Dependabot alerts of the project, so turn them on
  in its settings.

Renovate finds `mise.toml` in the root and in `.config` by itself. Give any other path in `mise.managerFilePatterns`.

## Project checks

`setup-checks` installs the project's mise tools. In a project with a `.vale.ini` it also restores or fetches the Vale
packages. [`checks`](.github/actions/checks/README.md) then runs `mise run check`:

```yaml
name: Project checks
on:
  pull_request:
    types: [opened, ready_for_review]
permissions:
  contents: read
jobs:
  checks:
    if: github.event.pull_request.draft == false
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v7.0.1
        with:
          ref: ${{ github.event.pull_request.head.sha }}
          persist-credentials: false
      - uses: kvokka/gh-workflows/.github/actions/setup-checks@REVISION
      - name: Run project checks
        uses: kvokka/gh-workflows/.github/actions/checks@REVISION
```

## Environment changes

[`environment`](.github/actions/environment/README.md) keeps one comment on a pull request that changes variables in a
`mise.toml`. It reads the pull request through the API. The workflow never checks out its code:

```yaml
name: Review environment variables
on:
  pull_request:
    types: [opened, ready_for_review]
permissions:
  contents: read
  pull-requests: write
jobs:
  report:
    if: github.event.pull_request.draft == false
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: kvokka/gh-workflows/.github/actions/environment@REVISION
```

A project can keep a catalog in its own `standards/environment.toml` for the comparison. To start from a
shared catalog, put the file in the workspace first and name its path in `standards`.

## Action durations

[`performance`](.github/actions/performance/README.md) keeps one comment with the slow steps of the tracked workflows.
List the names of those workflows in `workflow_run` and their files in `targets`:

```yaml
name: Monitor action durations
on:
  workflow_run:
    workflows: [Project checks]
    types: [completed]
permissions:
  actions: read
  contents: read
  pull-requests: write
jobs:
  report:
    if: github.event.workflow_run.conclusion == 'success'
    concurrency: action-durations-${{ github.event.workflow_run.pull_requests[0].number || github.event.workflow_run.head_sha }}
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: kvokka/gh-workflows/.github/actions/performance@REVISION
        with:
          targets: |
            {"checks.yml": {"events": ["pull_request"], "steps": ["Run project checks"]}}
```

To refresh the comment by hand, add `workflow_dispatch` with a required input `pull_request` and let `if` accept it.

The reports install their own programs from the [mise.toml](mise.toml) and [lockfile](mise.lock) of this
repository. They ignore the tools of the runner and of the calling project, because they can write comments.

## Development

Run `mise install`, then `mise run check`. The [checks](.github/workflows/checks.yml) of a pull request run the Git hooks
workflow from the same commit. The pin of the dotfiles stands in
[git-hooks.yml](.github/workflows/git-hooks.yml), and [Renovate](renovate.json) updates it.

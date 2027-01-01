# Reusable workflows and actions

Replace `VERSION` in the examples with the tag of the
[latest release](https://github.com/kvokka/gh-workflows/releases/latest), such as `v0.0.1`.

| Name | What it does |
| --- | --- |
| [Git hooks](#git-hooks) | Runs the shared Git hooks and those of the project on a pull request |
| [Laws and documentation](#laws-and-documentation) | Checks the documentation and reports changes to laws, owner decisions and documents, and known vulnerabilities |
| [Releases](#releases) | Keeps a pull request with the next version and its content, and publishes the release after its merge |
| [Commands](#commands) | The same checks for a commit or a terminal, and two more: markers and file length |
| [Renovate preset](#renovate-preset) | Updates the pins of this repository, the mise tools and the actions of a project |
| [Project checks](#project-checks) | Runs the project's `check` task within its time budget |
| [Tool setup](#project-checks) | Installs the project's mise tools and Vale packages |
| [Environment changes](#environment-changes) | Comments on changed variables in `mise.toml` |
| [Action durations](#action-durations) | Comments on steps that became slow |

## Choose a runner

Git hooks, Laws and documentation, and Release use `ubuntu-latest` by default.
Public repositories always use GitHub-hosted runners, even when the caller sets `runner`.

In a private repository, pass one Linux runner label as a string. Replace
`private-linux` with your label in this job fragment.

```yaml
  hooks:
    uses: kvokka/gh-workflows/.github/workflows/git-hooks.yml@VERSION
    with:
      runner: private-linux
```

The label applies to every job on a push to the default branch or a pull request that a user opens
from the same repository. Forks, bot authors, Dependabot runs on pull requests, other events and an empty
label use `ubuntu-latest`. If no runner matches the label, the job waits in the queue.

Restrict runner access in GitHub to repositories where you trust everyone who can push.
You need a Docker daemon if your own tasks use one.
On a self-hosted runner, each job starts with fresh mise settings and state. Installed tools stay on the
machine. The workflows leave them out of the GitHub Actions cache.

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
    uses: kvokka/gh-workflows/.github/workflows/git-hooks.yml@VERSION
```

Don't add `push` for the default branch: it would repeat the checks of the pull request after the merge. The
[release](#releases) checks the merged code. The workflow still accepts `push` from projects that use it. Other events
fail.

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
    uses: kvokka/gh-workflows/.github/workflows/git-hooks.yml@VERSION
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
    uses: kvokka/gh-workflows/.github/workflows/laws-and-docs.yml@VERSION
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
    uses: kvokka/gh-workflows/.github/workflows/laws-and-docs.yml@VERSION
    with:
      documentation: false
```

The run then has a job `no-documentation` with a notice. That job fails once the project has a `.vale.ini`, and without
this input a missing one fails the job `documentation`.

## Releases

[Release Please](https://github.com/googleapis/release-please) keeps one open pull request with the next version. It lists
every pull request merged since the last release. To release, merge it. The workflow then checks that commit and publishes
its files, with the same list as notes. It doesn't need a secret:

```yaml
name: Release
on:
  push:
    branches: [main]
permissions:
  contents: write
  issues: write
  pull-requests: write
jobs:
  release:
    uses: kvokka/gh-workflows/.github/workflows/release.yml@VERSION
    with:
      files: release-files
```

An ordinary merge to `main` costs one short job that updates the release pull request. The checks of that pull request wait
for an approval. Leave them waiting: the release runs the [project checks](#project-checks) itself.

### Set up a project

1. In **Settings > Actions > General**, turn on `Allow GitHub Actions to create and approve pull requests`. That takes an
   admin of the repository.
2. In **Settings > General**, turn off `Allow merge commits` and [merge with squash](#merge-with-squash).
3. Add `release-please-config.json`:

   ```json
   {
     "$schema": "https://raw.githubusercontent.com/googleapis/release-please/main/schemas/config.json",
     "release-type": "simple",
     "include-component-in-tag": false,
     "bump-minor-pre-major": true,
     "changelog-type": "github",
     "skip-changelog": true,
     "draft": true,
     "packages": { ".": {} }
   }
   ```

   The workflow requires `draft`, so that a release gets its files before anyone sees it. The `github` type lists each pull
   request once, `docs` and `chore` included. GitHub Releases keep the notes, so `skip-changelog` leaves out a
   `CHANGELOG.md`. [More settings](https://github.com/googleapis/release-please/blob/main/docs/manifest-releaser.md) update
   the version in other files.
4. Add `.release-please-manifest.json` with the version of the last release, such as `{ ".": "0.0.1" }`. The tag of
   that release starts with `v`.
5. If the release has files, write a mise task that puts them into `dist` and name it in `files`. The task finds the
   version in `.release-please-manifest.json`. Without files, leave out `files`.

Commit messages decide on the version: `fix` and other types raise the patch version, `feat` the minor one, and a breaking
change the major one, or the minor one before 1.0.

### Merge with squash

Release Please reads the commits of `main` from the newest one down to the last release. An ordinary merge keeps the old dates
of the commits it brings. If a pull request started before the last release, its breaking change doesn't raise the version, and
a changelog can miss it entirely. A squash puts one new commit on top, with the title of the pull request. For a
pull request with one commit, GitHub suggests the title of that commit instead.

### Separate components

A repository can release parts with versions of their own, such as plugins. They share one release pull request. In
`release-please-config.json`, leave out `include-component-in-tag`, `changelog-type` and `skip-changelog`. List each part
under `packages` with its `component`, and give the manifest a version for each path. Each part then gets a `CHANGELOG.md` and
a tag such as `gate-guard-v0.1.0`. For an example, see the repository
[kvokka-harness-plugins](https://github.com/kvokka/kvokka-harness-plugins).

An empty commit with `Release-As` sets the version of every part. To set one, put that line in a commit that changes the part.

### Release

Merge the release pull request. The run on `main` creates the tag and publishes the release as its last step. A pull request
merged seconds earlier still joins the notes, but the version stays as announced.

To choose the version yourself, merge a pull request with an empty commit first:

```sh
git commit --allow-empty -m "chore: Release 1.0.0" -m "Release-As: 1.0.0"
```

### After a failure

GitHub notifies the person who merged. Until the last step, nobody sees a release and it doesn't have a tag.

- If something outside the code failed, rerun the failed jobs. They finish the same release. The next merge to `main` tries
  again too.
- If the code needs a fix, first remove the label `autorelease: pending` from the merged release pull request. Then merge
  the fix together with a revert of that pull request. Release Please opens a new one with the same version.

## Commands

One line in `mise.toml` installs the commands from a release of this repository:

```toml
[tools]
"github:kvokka/gh-workflows" = "VERSION"
```

| Command | What it does | Needs |
| --- | --- | --- |
| `check-markers` | Finds markers of laws and owner decisions outside their permitted places | |
| `check-file-lines` | Finds source files that exceed the line limit | |
| `check-docs` | Checks prose with Vale and links with Lychee | Vale, Lychee |
| `report-laws` | Prints what a branch changes in laws, owner decisions and documents | The program `yq` |
| `report-vulnerabilities` | Prints the known vulnerabilities of tools, actions and packages | `yq` |

Each prints its findings and exits with 1 on a violation or an error, and with 0 otherwise. A report has no violations. They need Python 3.15. Pin it in the `mise.toml` of the project together with the programs of the last column. `--help` lists the options of the last
three.

### Hook steps

Call the first two by name in `hk.pkl`. Each commit runs them on the staged files. In CI, the
[Git hooks](#git-hooks) workflow runs them on every file:

```pkl
amends "hk:/Config.pkl"

steps {
  ["markers"] { check = "check-markers" }
  ["file_lines"] { check = "check-file-lines {{files}}" }
}
```

- **`check-markers`** reads every file in the Git index. The settings list the paths where the crown may mark an owner
  decision and the scales a law.
- **`check-file-lines`** counts the lines of the source files you pass, or of every tracked one. It leaves out generated
  and vendored files. If a formatter in the same `hk.pkl` changes a file, hk runs this check after it.

### Documentation

Run `check-docs` in the root of the project. It checks every file that Git doesn't ignore, or the files you name, and
fails if it finds none. `--offline` leaves out links to the web. It runs the versions of Vale and Lychee that `mise.toml`
pins and reports a missing one. After five minutes it stops both. A timeout or an interruption keeps the findings so far.

Without `--offline`, Lychee requests every web address in these files, also in the values of a configuration. It leaves out
addresses that have no public page in any project:

- `localhost` and private IP addresses.
- Host names of a private network: without a dot, or in `.internal` or `.local`.
- Addresses with a brace that a template or code fills in, such as `https://github.com/{owner}`.

Put the exceptions of the project in `lychee.toml` in its root, each with the reason. They add to the defaults:

```toml
# Files whose addresses only programs call. Lychee skips them as a whole, with their local links.
exclude_path = ["^config/models[.]json$"]

# The base URL of an API has no page.
exclude = ["^https[:]//api[.]example[.]com/v1$"]
```

`[:]` keeps Lychee from reading the pattern as a link. `.lycheeignore` takes patterns for addresses too. To request an
address that the last two defaults leave out, add a pattern to `include`.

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

- **Schedule.** Renovate can create and update branches all day on Sundays. It uses Coordinated Universal Time by default.
- **This repository:** one pull request moves the workflows, `mise.toml` and `mise.lock` to a new release. Pin the workflows
  and the commands to its tag.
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
      - uses: kvokka/gh-workflows/.github/actions/setup-checks@VERSION
      - name: Run project checks
        uses: kvokka/gh-workflows/.github/actions/checks@VERSION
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
      - uses: kvokka/gh-workflows/.github/actions/environment@VERSION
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
      - uses: kvokka/gh-workflows/.github/actions/performance@VERSION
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

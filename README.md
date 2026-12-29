# gh-workflows

Reusable GitHub workflows and actions. Replace `REVISION` in the examples with the full hash of a commit on `main`.

| Name | What it does |
| --- | --- |
| [Git hooks](#git-hooks) | Runs the shared Git hooks and those of the project on a pull request |
| [Checks for hk](#checks-for-hk) | Three commands for a project's own hooks: markers, file length and changelog |
| [Engineering principles](#engineering-principles) | Checks the laws, owner decisions and documentation of a project |
| [checks](#project-checks) | Runs the project's `check` task within its time budget |
| [setup-checks](#project-checks) | Installs the project's mise tools and Vale packages |
| [environment](#environment-changes) | Comments on changed variables in `mise.toml` |
| [performance](#action-durations) | Comments on steps that became slow |

## Git hooks

The workflow runs the global [hk](https://hk.jdx.dev) hooks of [kvokka/dotfiles](https://github.com/kvokka/dotfiles)
together with the hooks of the project. A project never copies the global ones. This is the whole workflow file:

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

### What the project declares

- `hk.pkl` with its own steps alone. Put them in the top-level `steps`, so that `hk check` and a commit run the same
  ones. A step with the name of a global one replaces it. Without `hk.pkl` the global hooks run alone.
- `mise.toml` with the tools that its own steps need and the
  [global layer](https://github.com/kvokka/dotfiles/blob/master/home/dot-config/mise/conf.d/hooks.toml) lacks. A version
  in the project wins over the global one.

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

### What fails the job

- **Files:** the `pre-commit` hook runs in check mode on every tracked file, all of them staged. It fails on a failed
  step, on a changed file, and on a suggestion, warning or error in the output of a step that passed. It also fails on
  a step without a `check` command, since hk would skip it, and when no step ran.
- **Commit messages:** the `commit-msg` hook runs on each commit that the pull request or push adds.
- **History:** Gitleaks scans each of those commits, so it finds a secret that a later commit removes.

All three run even if one fails. hk adds annotations and a job summary. A stage that takes too long stops the job's
check with an error: 8 minutes for files, 1 for messages and 2 for history.

A tool that exits with zero on a warning has to show it as `warning: text` or `file:line:column: warning: text`.
For any other format, configure the tool to fail in the step.

The hooks run without the history of the project: Git shows them a repository without commits, where every file is
staged. Set `clean_git_env = true` on a step that needs the real one or creates its own.

## Checks for hk

Three commands for the hooks of a project. They run on a commit and, through the [Git hooks](#git-hooks) workflow, on the
whole tree in CI. One line in `mise.toml` installs all three from a commit of this repository:

```toml
[tools]
"http:gh-workflows" = { version = "REVISION", url = "https://github.com/kvokka/gh-workflows/archive/{{ version }}.tar.gz", strip_components = 1, bin_path = "checks/bin" }
```

Call the ones you need by name in `hk.pkl`:

```pkl
amends "hk:/Config.pkl"

steps {
  ["markers"] { check = "check-markers" }
  ["file_lines"] { check = "check-file-lines {{files}}" }
  ["changelog"] { check = "check-changelog" }
}
```

- **`check-markers`** reads every file in the Git index. The crown may mark an owner decision and the scales a law only in
  the paths that the settings list.
- **`check-file-lines`** counts the lines of the source files you pass, or of every tracked one. It leaves out generated
  and vendored files. If a formatter in the same `hk.pkl` changes a file, hk runs this check after it.
- **`check-changelog`** checks that `CHANGELOG.md` holds the current major release and that `engineering/changelog_history`
  holds an archive for each earlier one. It passes in a project whose settings don't ask for a changelog.

Each prints the file and the reason and exits with 1 on a violation, and with 0 otherwise. They need Python 3.15, which
the global hooks bring along.

The settings are in `.engineering-principles.toml` in the root of the project. The checks read the staged version. Without
the file they use [the defaults](checks/defaults.toml). Write only what differs:

```toml
changelog = true
decisions = ["docs/", "AGENTS.md#Owner decisions"]
laws = ["engineering/laws/"]

[sourceFiles]
maxLines = 600
extensions = ["py", "mjs"]
ignore = ["/api/clients/**"]
```

A path in `decisions` or `laws` that ends with a slash covers the `.md` files below it except `README.md` and `AGENTS.md`.
A heading after `#` limits the permission to that section. `ignore` takes
[Git ignore patterns](https://git-scm.com/docs/gitignore#_pattern_format) and adds to the defaults. Every other key
replaces its default. Other tools can keep settings in the same file, so the checks skip a key they don't know outside
`sourceFiles`.

## Engineering principles

The workflow runs the checks of the private repository kvokka/engineering-principles on a project that keeps its laws
and documentation in the same layout. Both repositories share one set of checks, and the code of the checks stays
private: the workflow fetches one pinned commit of it for the run.

```yaml
name: Engineering principles
on:
  pull_request:
    types: [opened, ready_for_review]
  pull_request_target:
    types: [opened, ready_for_review]
permissions:
  contents: read
  pull-requests: write
jobs:
  principles:
    uses: kvokka/gh-workflows/.github/workflows/engineering-principles.yml@REVISION
    secrets:
      ENGINEERING_PRINCIPLES_KEY: ${{ secrets.ENGINEERING_PRINCIPLES_KEY }}
```

- **`documentation`** runs on `pull_request`. It checks the prose with Vale and the local links with Lychee. The project
  needs a `.vale.ini`, and Python 3.15, Vale and Lychee in its `mise.toml`.
- **`reports`** runs on `pull_request_target` and never checks out the pull request. One comment lists the changed
  documents with the diffs of laws and owner decisions. Another compares the
  [environment variables](.github/actions/environment/README.md) with the shared catalog and that of the project.

GitHub gives a skipped job for the other event of each run. The comments and logs show the content of the project, and
the names of the plugin's presets when its laws change.

The key is a read-only deploy key of kvokka/engineering-principles. Its owner creates it once and adds the private half
to each project:

```sh
ssh-keygen -t ed25519 -N '' -C gh-workflows -f ./principles-key
gh repo deploy-key add ./principles-key.pub --repo kvokka/engineering-principles --title gh-workflows
gh secret set ENGINEERING_PRINCIPLES_KEY --repo OWNER/PROJECT < ./principles-key
rm ./principles-key ./principles-key.pub
```

Anyone who can push a branch to a project with this secret can read the private repository. Without the secret the jobs
fail. That includes `documentation` on a pull request from a fork or from Dependabot.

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
`mise.toml`. It reads the pull request through the API, so the workflow never checks out its code:

```yaml
name: Review environment variables
on:
  pull_request_target:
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

It compares the project with the catalog in its own `standards/environment.toml`, if there is one. The
[engineering principles](#engineering-principles) workflow includes this report and starts from the shared catalog,
so use one of the two.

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

The reports of variables and durations install their own Python and `gh` from the [mise.toml](mise.toml) and [lockfile](mise.lock) of this
repository. They ignore the tools of the runner and of the calling project, because they can write comments.

## Development

Run `mise install`, then `mise run check`. The [checks](.github/workflows/checks.yml) of a pull request run the Git hooks
workflow from the same commit. The commit of the dotfiles is pinned once, in
[git-hooks.yml](.github/workflows/git-hooks.yml), and Renovate updates it.

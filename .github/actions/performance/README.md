# Action durations

The action keeps one comment on each pull request with the alerts of the latest successful run of each tracked
workflow on the current commit. When no alerts remain, it removes the comment.

It compares each step with the successful runs that finished before the pull request opened, so repeated runs on the
pull request leave that baseline unchanged. The table shows increases, slow steps, and steps without an earlier
measurement. It omits skipped steps and workflows without a run.

In `targets`, list each workflow file, its pull request events (`pull_request` or `pull_request_target`), and the exact
step names. Give each measured step a unique name in its job. GitHub reports a composite action as one step, so keep
checkout, installation, and cleanup in steps of their own.

| Input | Default | Meaning |
| --- | ---: | --- |
| `history` | 5 | Number of earlier runs in the mean |
| `increase-percent` | 10 | Smallest increase to report, relative to the mean |
| `increase-seconds` | 15 | Smallest increase to report, in seconds. The report requires both |
| `max-seconds` | 600 | Report every step that takes longer |

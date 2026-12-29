# Shared libraries

The directory [git-hooks](git-hooks) holds the scripts of the [Git hooks workflow](../workflows/git-hooks.yml).
[archive.sh](archive.sh) builds the archive for a [release](../../README.md#releases) of this repository.

The Python modules serve the pull request reports:

- [github_api.py](github_api.py) sends the requests. It limits the time of each call and repeats reads after transient
  faults. A write whose answer got lost raises `TransientError`. Look up its result before repeating it.
- [pull_request.py](pull_request.py) reads revisions and keeps one bot comment for each report. If a push arrives while
  a report runs, it starts that report again on the new commit. A run without the right to comment shows the report in
  its summary.

They share the code that quotes untrusted text with the [commands](../../checks).

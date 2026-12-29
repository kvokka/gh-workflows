# Environment changes

The action compares the variables in `[env]` of each changed `mise.toml` with the merge base of the pull request.
It parses the files as data, without evaluating the project's configuration.

It compares the project with a catalog of standard variables. The catalog starts with the shared file that the workflow
names in `standards`, and the project's own `standards/environment.toml` adds to it. If both have a variable, the
project's entry wins. Both files are optional. Each table is a variable:

```toml
[CI_BUDGET_SECONDS]
default = 300
description = "Time limit in seconds for the full CI command."
```

The report shows the defaults of the catalog in full and lists changes to the project's own catalog. It reads that
catalog from the pull request, so a variable can come with its standard. It shows the project's
value only if the catalog gives the variable a numeric default and the value is a number. It hides every other value.
`Default` marks a fallback for an unset or empty variable. A direct assignment overrides the environment.

Select a variable to open its declaration or, when the action can't locate the line, its file.
For removals, the link opens the merge base. The comment covers the commit in its heading.

# Environment changes

The action compares the variables in `[env]` of each changed `mise.toml` with the merge base of the pull request.
It parses the files as data, without evaluating the project's configuration.

In `standards`, name a TOML catalog in the checkout to compare the project with. Each table is a variable:

```toml
[CI_BUDGET_SECONDS]
default = 300
description = "Time limit in seconds for the full CI command."
```

The report shows the defaults of the catalog in full and lists changes to the catalog itself. It shows the project's
value only if the catalog gives the variable a numeric default and the value is a number. It hides every other value.
`Default` marks a fallback for an unset or empty variable. A direct assignment overrides the environment.

Select a variable to open its declaration or, when the action can't locate the line, its file.
For removals, the link opens the merge base. The comment covers the commit in its heading.

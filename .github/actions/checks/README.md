# Project checks

Start from a clean checkout with the project's mise tools installed. The action runs the mise task `check`.
To run another one, pass its name in `task`. The step fails if the task fails or leaves changes to tracked
files or the Git index. Untracked build output can stay in the checkout.

The action reads the mise environment of the project. It stops the task after `CI_BUDGET_SECONDS`, 300 by default.
It passes on `TEST_BUDGET_SECONDS`, 20 by default, for the project's test runner to enforce on each test.
After a failure the other tasks still run. Set `collect-failures` to `false` to stop at the first one.

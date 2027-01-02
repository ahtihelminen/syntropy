# syntropy

A terminal workspace for your day with [conveyor](https://github.com/ahtihelminen/conveyor). It is a
coding agent and your issue board in one window, so you stop switching between the two.

What it is for, and what it will not do, is in [CONVEYOR.md](CONVEYOR.md).

## Run it

Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and a working `claude` login.

```
uv sync --frozen
uv run syntropy
```

## Set up conveyor

Before `/issues` works, do this and then start syntropy:

1. Install [conveyor](https://github.com/ahtihelminen/conveyor), so that `conveyor` is on your
   `PATH`.
2. Set `CONVEYOR_CONFIG` to your conveyor config file.

To work on an item from the board, the agent also needs the conveyor skills. If they are not
installed as a Claude Code plugin, set `SYNTROPY_PLUGIN_DIR` to the plugin's folder.

Syntropy reads conveyor by running these commands. Set a variable to run something else:

| Variable | Replaces |
| --- | --- |
| `SYNTROPY_ITEMS_COMMAND` | `conveyor issues --json` |
| `SYNTROPY_REPORT_COMMAND` | `conveyor report --since <window> --json` |
| `SYNTROPY_STATUS_COMMAND` | `conveyor status --json` |
| `SYNTROPY_JOB_COMMAND` | `conveyor job`; the job number and `--json` are added |
| `SYNTROPY_JOBS_COMMAND` | `conveyor jobs --json` and `conveyor jobs --all --json` |

A replaced report command gets no window, so `/morning 7d` does not change what it reads.

## Use it

Syntropy carries on your own last conversation in the project folder, not one from an issue tab.
An item's tab carries on that item's own conversation when you open it again.
The item tabs that were open come back after a restart, and send nothing until you do.
`uv run syntropy --new` starts fresh ones and opens no item tabs.

Type to talk to the agent. `shift+tab` switches between manual mode, where you approve each change,
and auto mode, where the agent goes on by itself.

## Commands

- `/issues` shows the open work as a board.
- `/belt` shows the belt's lanes and what waits for you.
- `/morning` goes through what waits for you; `/morning 7d` looks back 7 days.
- `/jobs` lists the belt's recent jobs.
- `/new` starts a new conversation and `/clear` only clears the screen.
- `/sessions` lists the open tabs and `/close` closes the current one.
- `/focus` shows only the answers, `/copy` copies the last reply.
- `/help` lists the commands and `/quit` leaves.

## Develop

```
make check
```

runs Ruff and the tests. Read [AGENTS.md](AGENTS.md) before you change anything.

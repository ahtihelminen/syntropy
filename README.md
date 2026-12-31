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

Syntropy carries on your own last conversation in the project folder, not one from an issue tab.
`uv run syntropy --new` starts a fresh one.

Type to talk to the agent. `shift+tab` switches between manual mode, where you approve each change,
and auto mode, where the agent goes on by itself.

## Develop

```
make check
```

runs Ruff and the tests. Read [AGENTS.md](AGENTS.md) before you change anything.

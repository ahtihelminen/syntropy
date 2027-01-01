## Start here

- Setup: `uv sync --frozen`.
- One test: `uv run --frozen pytest -q tests/test_x.py -k name`.
- Read in order: `CONVEYOR.md` (what the project is for), `README.md`, then the code.
- Protected paths: `AGENTS.md`, `CONVEYOR.md`, `Makefile`, `pyproject.toml`, `uv.lock` and
  `.github/` change only in a pull request the owner merges.

## Code

The code should stay as human readable as possible in this early stage.

- Python 3.12 or newer. Runtime dependencies are `textual` and `claude-agent-sdk`; do not add
  another without the owner's yes.
- The screen is Textual. Colours, borders and spacing live in one `.tcss` stylesheet, never as
  literals in Python.
- The agent sits behind a small interface (`ask`, `set_mode`). Screens use the interface and never
  the SDK directly, so a test can replace the agent.
- Use clear variable names, remove redundant type checks and error handling, and keep added lines
  few.
- Ruff must pass without warnings: `uv run --frozen ruff check .`. Never silence a rule with
  `# noqa` unless the owner asks.

## Tests

The gate is `make check` (ruff check, ruff format --check, then pytest). All must be clean before every commit.

- Write the failing test first, read the failure, then write the minimal code. Fix a bug with a
  regression test that fails before the fix.
- Name tests as sentences.
- Test screens with Textual's `run_test` and a scripted fake agent. No test touches the network, a
  real agent, a real tracker or a real terminal.
- Never use a real `sleep` in a test; wait on the app with `pilot.pause()`.

## Git

`dev` is the integration branch. Feature branches land on it through pull requests, and the owner
promotes `dev` to `main`.

- Branch from `origin/dev`: `<type>/<short-slug>` with `feat/`, `fix/`, `refactor/`, `chore/`,
  `docs/` or `test/`.
- Commit subjects use a conventional prefix, lowercase after the colon, about 5 to 10 words. One
  commit per green cycle.
- Open the pull request against `dev`, and run `make check` first. Merging is the owner's call.
- Never push to `dev` or `main`, and never force-push except `--force-with-lease` on your own branch.

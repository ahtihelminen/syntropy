"""Slash commands: a registry, and the commands every session has."""

from collections import namedtuple

from syntropy.belt_screen import BeltScreen
from syntropy.board_screen import BoardScreen
from syntropy.lines import chat_line
from syntropy.morning_screen import MorningScreen

Command = namedtuple("Command", "summary run")

COMMANDS = {}


def register(name, summary, run):
    """Add /name. `run` is called with the app."""
    COMMANDS[name] = Command(summary, run)


def notice(app, text):
    app.show(chat_line("notice", text))


def run_command(app, line):
    """Run the registered command the line names. Return False for any other text.

    Text with more on a later line is a prompt, even if it starts with a command's name.
    """
    name, *_ = [*line.removeprefix("/").split(), ""]
    if name not in COMMANDS or "".join(line.splitlines()[1:]).strip():
        return False
    COMMANDS[name].run(app)
    return True


def command_rows():
    """Each command as one line, with the summaries in a column."""
    width = max(map(len, COMMANDS)) + 3
    return {name: f"{'/' + name:<{width}}{command.summary}" for name, command in COMMANDS.items()}


def show_help(app):
    notice(app, "\n".join(command_rows().values()))


def clear_log(app):
    app.deny_pending_approvals()
    app.active.log.remove_children(".line")


def list_sessions(app):
    rows = [f"{n} {session.name}{' (here)' * (session is app.active)}"
            for n, session in enumerate(app.sessions, 1)]
    notice(app, "\n".join(rows))


def close_tab(app):
    if app.active is app.operator:
        notice(app, "the operator tab stays: it cannot be closed")
    else:
        app.run_worker(app.close_session(app.active))


def toggle_focus(app):
    app.focus_mode = not app.focus_mode
    state = "on: only answers are" if app.focus_mode else "off: every step is"
    notice(app, f"focus {state} shown")


def open_board(app):
    app.push_screen(BoardScreen(app.client))


def open_morning(app):
    app.push_screen(MorningScreen(app.client))


def open_belt(app):
    app.push_screen(BeltScreen(app.client))


register("help","List the commands.", show_help)
register("clear", "Clear the conversation on screen.", clear_log)
register("quit", "Leave Syntropy (or press ctrl+c twice).", lambda app: app.exit())
register("focus", "Switch between the answer only and every step.", toggle_focus)
register("issues", "Show the open work as a board.", open_board)
register("sessions", "List the open sessions (alt+1..9 to switch).", list_sessions)
register("morning", "Decide what the night left for you.", open_morning)
register("belt", "Show the belt's lanes and what waits for you.", open_belt)
register("close","Close this tab and return to the operator.", close_tab)

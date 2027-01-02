"""Slash commands: a registry, and the commands every session has."""

import re
from collections import namedtuple

from syntropy.belt_screen import BeltScreen
from syntropy.board_screen import BoardScreen
from syntropy.jobs_screen import JobsScreen
from syntropy.lines import chat_line
from syntropy.morning_screen import MorningScreen
from syntropy.session import FORGET

Command = namedtuple("Command", "summary run takes_argument")

COMMANDS = {}


def register(name, summary, run, takes_argument=False):
    """Add /name. `run` is called with the app, then any argument the command takes."""
    COMMANDS[name] = Command(summary, run, takes_argument)


def notice(app, text):
    app.show(chat_line("notice", text))


def run_command(app, line):
    """Run the registered command the line names. Return False for any other text.

    Text with more on a later line is a prompt, even if it starts with a command's name.
    """
    name, *words = line.removeprefix("/").split() or [""]
    if name not in COMMANDS or "".join(line.splitlines()[1:]).strip():
        return False
    command = COMMANDS[name]
    argument = [" ".join(words)] if words and command.takes_argument else []
    command.run(app, *argument)
    return True


def command_rows(agent_commands=()):
    """Each command as one line, with the summaries in a column. The agent's follow syntropy's."""
    summaries = {name: command.summary for name, command in COMMANDS.items()}
    for name, description in dict(agent_commands).items():
        summaries.setdefault(name, description)  # of two with one name, only syntropy's runs
    width = max(map(len, summaries)) + 3
    return {name: f"{'/' + name:<{width}}{summary}" for name, summary in summaries.items()}


def show_help(app):
    notice(app, "\n".join([*command_rows().values(), "ctrl+j adds a new line to the prompt."]))


def clear_log(app):
    app.deny_pending_approvals()
    app.active.log.remove_children(".line")


def new_conversation(app):
    if app.active.busy:
        notice(app, "a turn is running, so /new changed nothing (escape stops it)")
        return
    if app.active.prompt_waiting():
        notice(app, "a prompt is still waiting to be sent, so /new changed nothing")
        return
    clear_log(app)
    app.active.prompts.put_nowait(FORGET)
    notice(app, "new conversation: the next prompt starts it")


def last_reply(log):
    """The texts of the last reply, which tool steps split into several lines."""
    texts = []
    for line in reversed(log.query(".line")):
        if line.has_class("agent") and not line.has_class("subagent"):
            texts.insert(0, line.source)
            if line.has_class("opening"):  # a turn without a prompt line of its own
                break
        elif line.has_class("user") and texts:
            break
    return "\n\n".join(texts)


def copy_reply(app):
    reply = last_reply(app.active.log)
    if not reply:
        notice(app, "nothing to copy: there is no reply yet")
        return
    app.copy_to_clipboard(reply)
    notice(app, "copied the last reply to the clipboard")


def list_sessions(app):
    rows = [
        f"{n} {session.name}{' (here)' * (session is app.active)}"
        for n, session in enumerate(app.sessions, 1)
    ]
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
    app.push_screen(BoardScreen(app.client, app.board_place))


def open_morning(app, window="24h"):
    # A positive number: at least one of its digits is not zero.
    if re.fullmatch(r"(?=[0.]*[1-9])[0-9]+(\.[0-9]+)?[hd]", window):
        app.push_screen(MorningScreen(app.client, window))
    else:
        notice(app, f"`{window}` is not a window: give hours or days, such as 72h or 7d")


def open_belt(app):
    app.push_screen(BeltScreen(app.client))


def open_jobs(app):
    app.push_screen(JobsScreen(app.client))


register("help", "List the commands.", show_help)
register("clear", "Clear the conversation on screen.", clear_log)
register("new", "Start a new conversation in this tab.", new_conversation)
register("quit", "Leave Syntropy (or press ctrl+c twice).", lambda app: app.exit())
register("focus", "Switch between the answer only and every step.", toggle_focus)
register("issues", "Show the open work as a board.", open_board)
register("sessions", "List the open sessions (alt+1..9 to switch).", list_sessions)
MORNING_SUMMARY = "Decide what waits for you (/morning 7d looks back 7 days)."
register("morning", MORNING_SUMMARY, open_morning, takes_argument=True)
register("belt", "Show the belt's lanes and what waits for you.", open_belt)
register("jobs", "List the belt's recent jobs and how each ended.", open_jobs)
register("close", "Close this tab and return to the operator.", close_tab)
register("copy", "Copy the agent's last reply to the clipboard.", copy_reply)

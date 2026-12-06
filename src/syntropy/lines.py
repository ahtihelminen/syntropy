"""One line of the conversation, shown exactly as written."""

from textual.widgets import Static

WORKING_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def working_text(tick, seconds):
    """One frame of the working indicator: a spinner, a short word and the seconds elapsed."""
    return f"{WORKING_FRAMES[tick % len(WORKING_FRAMES)]} working {seconds}s"


def chat_line(kind, text):
    return Static(text, classes=f"line {kind}", markup=False)

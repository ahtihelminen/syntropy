"""One line of the conversation, shown exactly as written."""

from textual.widgets import Static

WORKING_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def spinner_frame(tick):
    return WORKING_FRAMES[tick % len(WORKING_FRAMES)]


def working_text(tick, seconds, step=""):
    """One frame of the working indicator: a spinner, a short word, the seconds and the step."""
    text = f"{spinner_frame(tick)} working {seconds}s"
    return f"{text} · {step}" if step else text


def chat_line(kind, text):
    return Static(text, classes=f"line {kind}", markup=False)

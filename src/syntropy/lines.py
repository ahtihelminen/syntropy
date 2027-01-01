"""One line of the conversation, shown exactly as written."""

from textual.widgets import Static

WORKING_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def spinner_frame(tick):
    return WORKING_FRAMES[tick % len(WORKING_FRAMES)]


def working_text(tick, seconds, step="", queued=0):
    """One frame of the working indicator: spinner, word, seconds, step and prompts queued."""
    text = f"{spinner_frame(tick)} working {seconds}s"
    if step:
        text = f"{text} · {step}"
    return f"{text} · {queued} queued" if queued else text


def chat_line(kind, text):
    return Static(text, classes=f"line {kind}", markup=False)

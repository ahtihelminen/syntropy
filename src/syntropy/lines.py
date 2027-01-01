"""One line of the conversation, shown exactly as written."""

from rich.cells import cell_len, set_cell_size
from textual.widgets import Static

WORKING_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def spinner_frame(tick):
    return WORKING_FRAMES[tick % len(WORKING_FRAMES)]


def working_text(tick, seconds, step="", queued=0, width=0):
    """One frame of the working indicator: spinner, word, seconds, step and prompts queued."""
    text = f"{spinner_frame(tick)} working {seconds}s"
    if step:
        text = f"{text} · {step}"
    if not queued:
        return text
    count = f" · {queued} queued"
    room = width - cell_len(count)
    if width and cell_len(text) > room:  # cut here, or the stylesheet would cut off the count
        text = set_cell_size(text, room - 1) + "…"
    return text + count


def chat_line(kind, text):
    return Static(text, classes=f"line {kind}", markup=False)

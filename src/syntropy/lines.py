"""One line of the conversation, shown exactly as written."""

from textual.widgets import Static


def chat_line(kind, text):
    return Static(text, classes=f"line {kind}", markup=False)

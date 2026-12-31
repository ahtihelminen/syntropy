"""The box a prompt is typed or pasted into."""

from dataclasses import dataclass

from textual.message import Message
from textual.widgets import TextArea


class PromptBox(TextArea):
    """Keeps every line of what is typed or pasted, and `enter` sends it."""

    @dataclass
    class Submitted(Message):
        prompt_box: "PromptBox"
        text: str

    place = 0  # how many sent prompts back `up` has gone

    def action_cursor_up(self, select=False):
        sent = self.app.sent
        if self.place < len(sent):
            self.place += 1
            self.text = sent[-self.place]
            self.move_cursor(self.document.end)

    def check_action(self, action, parameters):
        # pageup and pagedown page the chat above the box, not the box itself.
        return not action.startswith("cursor_page")

    def _on_key(self, event):
        # Textual calls TextArea's handler next, which would add a line, unless it is prevented.
        if event.key == "enter":
            event.stop()
            event.prevent_default()
            self.place = 0
            self.post_message(self.Submitted(self, self.text))

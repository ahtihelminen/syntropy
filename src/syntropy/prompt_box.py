"""The box a prompt is typed or pasted into."""

from dataclasses import dataclass

from textual.message import Message
from textual.widgets import TextArea

REASON_PLACEHOLDER = "Type the reason for the denial"


class PromptBox(TextArea):
    """Keeps every line of what is typed or pasted. `ctrl+j` adds a line, and `enter` sends."""

    @dataclass
    class Submitted(Message):
        prompt_box: "PromptBox"
        text: str

    # While the arrows browse: the sent prompts and then what was being typed, with any edits.
    browsed = None
    place = 0  # the line of `browsed` that is in the box

    denying = None  # the card whose reason for the denial is being typed

    def ask_reason(self, card):
        """Take the reason for denying `card`, with what was being typed set aside."""
        self.denying = card
        self.usual_placeholder, self.placeholder = self.placeholder, REASON_PLACEHOLDER
        self.draft, self.text, self.browsed = self.text, "", None
        self.focus()

    def end_reason(self):
        """Go back to taking prompts. What was typed of a reason is dropped."""
        if self.denying:
            self.denying = None
            self.placeholder = self.usual_placeholder
            self.text, self.browsed = self.draft, None
            self.move_cursor(self.document.end)

    def recall(self, step):
        """Show the older (-1) or newer (1) line. False if there is none."""
        lines = self.browsed or [*self.app.sent[self.app.active.name], self.text]
        place = self.place if self.browsed else len(lines) - 1
        if not 0 <= place + step < len(lines):
            return False
        lines[place] = self.text
        self.browsed, self.place = lines, place + step
        self.text = lines[self.place]
        # The cursor lands where the same arrow goes on: the first row for up, the end for down.
        if step < 0:
            self.move_cursor((0, 0))
            self.action_cursor_line_end()
        else:
            self.move_cursor(self.document.end)
        return True

    def change_tab(self, name):
        """Browse the prompts of tab `name` instead, keeping the box and what was being typed."""
        if self.browsed and self.place < len(self.browsed) - 1:
            self.browsed = [*self.app.sent[name], self.text, self.browsed[-1]]
            self.place = len(self.browsed) - 2
        else:
            self.browsed = None  # what is in the box is what is being typed

    def action_cursor_up(self, select=False):
        first_row = self.navigator.is_first_wrapped_line(self.cursor_location)
        if select or not (first_row and self.recall(-1)):
            super().action_cursor_up(select)

    def action_cursor_down(self, select=False):
        last_row = self.navigator.is_last_wrapped_line(self.cursor_location)
        if select or not (last_row and self.recall(1)):
            super().action_cursor_down(select)

    def check_action(self, action, parameters):
        # pageup and pagedown page the chat above the box, not the box itself.
        return not action.startswith("cursor_page")

    def _on_key(self, event):
        # Textual calls TextArea's handler next, which would add a line, unless it is prevented.
        if event.key == "enter":
            event.stop()
            event.prevent_default()
            self.browsed = None
            self.post_message(self.Submitted(self, self.text))
        elif event.key == "ctrl+j":
            event.stop()
            event.prevent_default()
            self.replace("\n", *self.selection, maintain_selection_offset=False)
        elif event.key == "escape" and self.denying:
            event.stop()  # the app's escape would stop the turn
            event.prevent_default()
            self.denying.focus()

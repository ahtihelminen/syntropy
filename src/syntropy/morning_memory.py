"""The morning cards already decided, kept on disk so that a restart does not forget them."""

import json

from syntropy.agent import state_folder


class MorningMemory:
    def __init__(self):
        self.path = state_folder() / "morning" / "decided"
        self.choices = {}
        self.handed_over = set()  # the cards whose step went to the operator
        if self.path.exists():
            saved = json.loads(self.path.read_text())
            # Pairs, not an object: a job's number must not come back as text.
            self.choices = dict(saved["choices"])
            self.handed_over = set(saved["handed_over"])

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        saved = {"choices": list(self.choices.items()), "handed_over": list(self.handed_over)}
        self.path.write_text(json.dumps(saved))

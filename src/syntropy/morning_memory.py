"""The morning cards already decided, kept on disk so that a restart does not forget them."""

import json

from syntropy.agent import state_folder


class MorningMemory:
    def __init__(self):
        self.path = state_folder() / "morning" / "decided"
        self.choices = {}
        self.handed_over = set()  # the cards whose step went to the operator
        if self.path.exists():
            # Pairs, not an object: a job's number must not come back as text.
            self.choices = dict(json.loads(self.path.read_text()))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(list(self.choices.items())))

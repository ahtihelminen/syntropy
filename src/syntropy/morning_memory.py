"""The choices on the morning cards, kept on disk so that a restart does not forget them."""

import hashlib
import json

from syntropy.agent import state_folder


def read_decided(path):
    """The choices and the handed over cards in the file, or none if it cannot be read."""
    try:
        saved = json.loads(path.read_text())
        # Pairs, not an object: a job's number must not come back as text.
        return dict(saved["choices"]), set(saved["handed_over"])
    except (OSError, ValueError, KeyError, TypeError):
        return {}, set()


class MorningMemory:
    def __init__(self, project_dir):
        name = hashlib.sha256(str(project_dir).encode()).hexdigest()
        self.path = state_folder() / "morning" / name
        # The handed over are the cards whose step went to the operator.
        self.choices, self.handed_over = read_decided(self.path)

    def forget_deferred(self):
        """A deferred card was put off until the next queue, which is now."""
        self.choices = {card: kept for card, kept in self.choices.items() if kept != "deferred"}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        saved = {"choices": list(self.choices.items()), "handed_over": list(self.handed_over)}
        self.path.write_text(json.dumps(saved))

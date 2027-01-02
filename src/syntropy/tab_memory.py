"""The item tabs that are open, kept on disk so that a restart can reopen them."""

import hashlib
import json

from syntropy.agent import state_folder


class TabMemory:
    def __init__(self, project_dir):
        name = hashlib.sha256(str(project_dir).encode()).hexdigest()
        self.path = state_folder() / "tabs" / name

    def read(self):
        """The item keys in the order of their tabs, or none if the file cannot be read."""
        try:
            return list(json.loads(self.path.read_text())["items"])
        except (OSError, ValueError, KeyError, TypeError):
            return []

    def save(self, keys):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"items": keys}))

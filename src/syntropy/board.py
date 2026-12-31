"""Open issues as a board: parse a documented JSON list, then group it.

The input is a JSON list with one object per open issue:

    {"project": "syn", "key": "AB-1", "title": "Draw the outline",
     "status": "Open", "group": "AB-9", "epic": false, "agent": false,
     "held": false, "blocked_by": ["AB-0"]}

- Required: key, title, status and group, all strings. Statuses are whatever
  the data carries; nothing here knows their names.
- group is the parent's key. An empty group is listed under "no group".
- Optional: blocked_by, a list of keys, empty when missing. Only open issues
  are listed, so a key that is not in the list is finished and does not block.
- Optional: held (the belt has an open job on it) and agent (it carries the
  hand-over label), both booleans, false when missing.
- Optional: status_role, a string naming the part the status plays, empty when
  missing. The morning screen cards the items whose role is "inbox".
- Optional: epic (the item is a parent of others), a boolean, false when missing.
- Optional: assignee and branch, strings, and labels, a list of strings, each
  empty when missing or null. The item view shows them.
- Optional: excerpt, a string, the start of the item's description, empty when
  missing or null. The item view shows it.
- project is accepted and ignored, as is any other field.
"""

import json
from collections import Counter
from dataclasses import dataclass

NO_GROUP = "no group"


@dataclass(frozen=True)
class Item:
    key: str
    title: str
    status: str
    group: str
    blocked_by: tuple[str, ...]
    blocked: bool
    blocks: int
    held: bool
    agent: bool
    status_role: str
    epic: bool
    assignee: str
    labels: tuple[str, ...]
    branch: str
    excerpt: str

    @property
    def ready(self):
        """Whether the person can start it: nothing blocks it and it is not the belt's."""
        return not (self.blocked or self.held or self.agent or self.epic)

    @property
    def refusal(self):
        """Why enter does not start it, empty when it does."""
        if self.held:
            return f"The belt holds {self.key}."
        if self.epic:
            return f"{self.key} is an epic: pick one of its items."
        return ""


def parse_items(text):
    """Read the JSON text into items, in the order given."""
    entries = json.loads(text)
    open_keys = {entry["key"] for entry in entries}
    blocks = Counter(key for entry in entries for key in set(entry.get("blocked_by", ())))
    return [
        Item(
            key=entry["key"],
            title=entry["title"],
            status=entry["status"],
            group=entry["group"] or NO_GROUP,
            blocked_by=tuple(entry.get("blocked_by", ())),
            blocked=any(key in open_keys for key in entry.get("blocked_by", ())),
            blocks=blocks[entry["key"]],
            held=entry.get("held", False),
            agent=entry.get("agent", False),
            status_role=entry.get("status_role", ""),
            epic=entry.get("epic", False),
            assignee=entry.get("assignee") or "",
            labels=tuple(entry.get("labels") or ()),
            branch=entry.get("branch") or "",
            excerpt=entry.get("excerpt") or "",
        )
        for entry in entries
    ]


def tree(rows):
    """Return [(item, depth, parent_key), ...]: each item once, below its blockers among rows.

    The parent is the blocker the item is indented under, None at depth 0. In a cycle of
    blockers one item has to come first: it is listed at depth 0.
    """
    by_key = {item.key: item for item in rows}
    placed = {}

    def waiting_on(item):
        return [key for key in item.blocked_by if key in by_key and key not in placed]

    def place(root):
        # A stack, not recursion: a chain of blockers can be longer than Python recurses.
        stack = [(root, 0, None)]
        while stack:
            item, depth, parent = stack.pop()
            placed[item.key] = (item, depth, parent)
            freed = [
                other
                for other in rows
                if other.key not in placed
                and item.key in other.blocked_by
                and not waiting_on(other)
            ]
            stack += [(other, depth + 1, item.key) for other in reversed(freed)]

    for item in rows:
        if item.key not in placed and not waiting_on(item):
            place(item)
    # What is left is in a cycle or behind one. Follow the blockers until one repeats,
    # so that the item that starts the tree is in the cycle itself.
    for item in rows:
        while item.key not in placed:
            first, seen = item, set()
            while first.key not in seen:
                seen.add(first.key)
                first = by_key[waiting_on(first)[0]]
            place(first)
    return list(placed.values())


def group_items(items):
    """Return [(status, [(group, [item, ...]), ...]), ...], all in first-seen order."""
    by_status = {}
    for item in items:
        by_status.setdefault(item.status, {}).setdefault(item.group, []).append(item)
    return [(status, list(groups.items())) for status, groups in by_status.items()]

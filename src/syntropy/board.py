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
- Optional: project, a string naming the project the item belongs to, empty when
  missing or null.
- Any other field is accepted and ignored.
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
    project: str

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

    @property
    def handover_refusal(self):
        """Why h does not hand it to the belt, empty when it does."""
        if self.agent and not self.held:
            return f"{self.key} is already for the belt."
        return self.refusal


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
            project=entry.get("project") or "",
        )
        for entry in entries
    ]


def several_projects(items):
    """Whether items name more than one project, so that which is which has to be said."""
    return len({item.project for item in items if item.project}) > 1


def tree(rows):
    """Return [(item, depth, parent_key), ...]: each item once, below its blockers among rows.

    The parent is the blocker the item is indented under, None at depth 0. In a cycle of
    blockers one item has to come first: it is listed at depth 0, after every blocker
    outside the cycle.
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

    def in_cycle(item):
        seen = set()
        while item.key not in seen:
            seen.add(item.key)
            item = by_key[waiting_on(item)[0]]
        return item

    def upstream(item):
        found, stack = set(), [item]
        while stack:
            for key in waiting_on(stack.pop()):
                if key not in found:
                    found.add(key)
                    stack.append(by_key[key])
        return found

    def blocker_outside_cycle(item):
        """Return what item's cycle waits on from outside it, None when nothing."""
        above = upstream(item)
        cycle = [other for other in rows if other.key in above and item.key in upstream(other)]
        members = {other.key for other in cycle}
        return next(
            (by_key[key] for other in cycle for key in waiting_on(other) if key not in members),
            None,
        )

    # What is left is in a cycle or behind one. Start a cycle that waits on nothing outside it.
    for item in rows:
        while item.key not in placed:
            first = in_cycle(item)
            while outside := blocker_outside_cycle(first):
                first = in_cycle(outside)
            place(first)
    return list(placed.values())


def group_items(items):
    """Return [(status, [(group, [item, ...]), ...]), ...], all in first-seen order."""
    by_status = {}
    for item in items:
        by_status.setdefault(item.status, {}).setdefault(item.group, []).append(item)
    return [(status, list(groups.items())) for status, groups in by_status.items()]

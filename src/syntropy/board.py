"""Open issues as a board: parse a documented JSON list, then group it.

The input is a JSON list with one object per open issue:

    {"key": "AB-1", "title": "Draw the outline", "status": "Open",
     "group": "Layout", "blocked_by": ["AB-0"]}

- key, title, status and group are strings. Statuses and groups are whatever
  the data carries; nothing here knows their names.
- blocked_by is a list of keys. Only open issues are listed, so a key that is
  not in the list is finished and does not block.
"""

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    key: str
    title: str
    status: str
    group: str
    blocked_by: tuple[str, ...]
    blocked: bool


def parse_items(text):
    """Read the JSON text into items, in the order given."""
    entries = json.loads(text)
    open_keys = {entry["key"] for entry in entries}
    return [
        Item(
            key=entry["key"],
            title=entry["title"],
            status=entry["status"],
            group=entry["group"],
            blocked_by=tuple(entry["blocked_by"]),
            blocked=any(key in open_keys for key in entry["blocked_by"]),
        )
        for entry in entries
    ]


def group_items(items):
    """Return [(status, [(group, [item, ...]), ...]), ...], all in first-seen order."""
    by_status = {}
    for item in items:
        by_status.setdefault(item.status, {}).setdefault(item.group, []).append(item)
    return [(status, list(groups.items())) for status, groups in by_status.items()]

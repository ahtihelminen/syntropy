import json
import re
import tokenize
from pathlib import Path

from syntropy.board import group_items, parse_items, tree

FIXTURE = Path(__file__).parent / "fixtures" / "items.json"
SOURCE = Path(__file__).parent.parent / "src" / "syntropy"

FORBIDDEN_WORDS = [
    "linear", "github", "gitlab", "jira", "asana", "trello", "notion", "clickup",
    "todo", "backlog", "in progress", "done", "review", "canceled", "cancelled",
]  # fmt: skip


def find_forbidden_words(source_dir):
    """Return (file, word) for every forbidden word in a string, comment or bare name."""
    pattern = re.compile(r"\b(" + "|".join(FORBIDDEN_WORDS) + r")\b", re.IGNORECASE)
    found = []
    for path in Path(source_dir).rglob("*.py"):
        with path.open("rb") as source:
            tokens = list(tokenize.tokenize(source.readline))
        for before, token in zip([None, *tokens], tokens, strict=False):
            is_attribute = before is not None and before.string == "."
            if token.type in (tokenize.STRING, tokenize.COMMENT) or (
                token.type == tokenize.NAME and not is_attribute
            ):
                found += [(path.name, word) for word in pattern.findall(token.string)]
    return found


def test_the_fixture_parses_into_items():
    items = parse_items(FIXTURE.read_text())

    assert len(items) >= 4
    assert len({item.status for item in items}) >= 3
    assert len({item.group for item in items}) >= 2
    assert any(item.blocked_by for item in items)
    assert items[0].key == "AB-1"
    assert items[0].title == "Draw the outline"
    assert items[1].blocked_by == ("AB-1",)


def test_items_group_by_status_then_group_in_first_seen_order():
    items = parse_items(FIXTURE.read_text())

    board = group_items(items)

    shape = [
        (status, [(group, [item.key for item in members]) for group, members in groups])
        for status, groups in board
    ]
    assert shape == [
        ("Open", [("Layout", ["AB-1", "AB-2"]), ("Data", ["AB-6"])]),
        ("Active", [("Data", ["AB-3"]), ("Layout", ["AB-4"])]),
        ("Waiting", [("Data", ["AB-5"])]),
    ]


def test_an_item_is_blocked_when_a_blocker_is_still_open():
    items = {item.key: item for item in parse_items(FIXTURE.read_text())}

    assert items["AB-2"].blocked  # AB-1 is on the list
    assert not items["AB-1"].blocked  # nothing blocks it
    assert not items["AB-4"].blocked  # AB-0 is absent, so finished


def test_each_item_knows_how_many_listed_items_it_blocks():
    entry = {"title": "t", "status": "Open", "group": ""}
    items = parse_items(
        json.dumps(
            [
                {**entry, "key": "A-1", "blocked_by": ["A-0"]},
                {**entry, "key": "A-2", "blocked_by": ["A-1", "A-1"]},
                {**entry, "key": "A-3", "blocked_by": ["A-1"]},
                {**entry, "key": "A-4"},
            ]
        )
    )

    assert [item.blocks for item in items] == [2, 0, 0, 0]


def test_a_scrambled_vocabulary_fixture_groups_the_same():
    statuses = {"Open": "zx", "Active": "qq", "Waiting": "mm"}
    groups = {"Layout": "g9", "Data": "g1"}
    scrambled = [
        {**raw, "status": statuses[raw["status"]], "group": groups[raw["group"]]}
        for raw in json.loads(FIXTURE.read_text())
    ]

    original = group_items(parse_items(FIXTURE.read_text()))
    renamed = group_items(parse_items(json.dumps(scrambled)))

    def keys(board):
        return [[[i.key for i in members] for _, members in groups] for _, groups in board]

    assert keys(renamed) == keys(original)
    assert [status for status, _ in renamed] == ["zx", "qq", "mm"]


REAL_FIXTURE = Path(__file__).parent / "fixtures" / "conveyor_issues.json"


def test_output_in_the_real_shape_parses():
    items = parse_items(REAL_FIXTURE.read_text())

    assert [item.key for item in items] == ["AB-10", "AB-11", "AB-12"]
    assert [item.blocked for item in items] == [False, False, True]


def test_empty_group_is_no_group_and_same_parent_shares_a_group():
    items = parse_items(REAL_FIXTURE.read_text())

    assert items[0].group == "no group"
    board = group_items(items)
    shape = [
        (status, [(group, [i.key for i in members]) for group, members in groups])
        for status, groups in board
    ]
    assert shape == [
        ("Open", [("no group", ["AB-10"]), ("AB-10", ["AB-11"])]),
        ("Active", [("AB-10", ["AB-12"])]),
    ]
    same = parse_items(
        json.dumps(
            [
                {"key": "A-1", "title": "t", "status": "Open", "group": "A-0"},
                {"key": "A-2", "title": "t", "status": "Open", "group": "A-0"},
            ]
        )
    )
    assert [(g, [i.key for i in m]) for g, m in group_items(same)[0][1]] == [
        ("A-0", ["A-1", "A-2"])
    ]


def test_held_and_agent_are_read_and_false_when_missing():
    entry = {"title": "t", "status": "Open", "group": ""}
    items = parse_items(
        json.dumps(
            [
                {**entry, "key": "A-1", "held": True},
                {**entry, "key": "A-2", "agent": True},
                {**entry, "key": "A-3"},
            ]
        )
    )

    assert [(item.held, item.agent) for item in items] == [
        (True, False),
        (False, True),
        (False, False),
    ]


def test_epic_is_read_and_false_when_missing():
    entry = {"title": "t", "status": "Open", "group": ""}
    items = parse_items(
        json.dumps([{**entry, "key": "A-1", "epic": True}, {**entry, "key": "A-2"}])
    )

    assert [item.epic for item in items] == [True, False]


def test_assignee_labels_and_branch_are_read_and_empty_when_missing_or_null():
    entry = {"title": "t", "status": "Open", "group": ""}
    full = {"assignee": "Sam Example", "labels": ["agent", "ui"], "branch": "sam/a-1"}
    items = parse_items(
        json.dumps(
            [
                {**entry, "key": "A-1", **full},
                {**entry, "key": "A-2"},
                {**entry, "key": "A-3", "assignee": None, "labels": None, "branch": None},
            ]
        )
    )

    assert [(item.assignee, item.labels, item.branch) for item in items] == [
        ("Sam Example", ("agent", "ui"), "sam/a-1"),
        ("", (), ""),
        ("", (), ""),
    ]


def test_excerpt_is_read_and_empty_when_missing_or_null():
    entry = {"title": "t", "status": "Open", "group": ""}
    items = parse_items(
        json.dumps(
            [
                {**entry, "key": "A-1", "excerpt": "Draw it.\nThen fill it."},
                {**entry, "key": "A-2"},
                {**entry, "key": "A-3", "excerpt": None},
            ]
        )
    )

    assert [item.excerpt for item in items] == ["Draw it.\nThen fill it.", "", ""]


def test_project_is_read_and_empty_when_missing_or_null():
    entry = {"title": "t", "status": "Open", "group": ""}
    items = parse_items(
        json.dumps(
            [
                {**entry, "key": "A-1", "project": "maps"},
                {**entry, "key": "A-2"},
                {**entry, "key": "A-3", "project": None},
            ]
        )
    )

    assert [item.project for item in items] == ["maps", "", ""]


def rows_of(*entries):
    base = {"title": "t", "status": "Open", "group": ""}
    return parse_items(json.dumps([{**base, **entry} for entry in entries]))


def shape_of(rows):
    return [(item.key, depth, parent) for item, depth, parent in tree(rows)]


def test_a_blocked_item_follows_its_blocker_one_level_deeper():
    rows = rows_of(
        {"key": "A-1", "blocked_by": ["A-2"]},
        {"key": "A-2"},
        {"key": "A-3"},
        {"key": "A-4", "blocked_by": ["A-1"]},
        {"key": "A-5", "blocked_by": ["A-2"]},
    )

    assert shape_of(rows) == [
        ("A-2", 0, None),
        ("A-1", 1, "A-2"),
        ("A-4", 2, "A-1"),
        ("A-5", 1, "A-2"),
        ("A-3", 0, None),
    ]


def test_an_item_with_two_blockers_is_listed_once_after_both():
    rows = rows_of(
        {"key": "A-1"},
        {"key": "A-2", "blocked_by": ["A-1", "A-3"]},
        {"key": "A-3"},
    )

    assert shape_of(rows) == [("A-1", 0, None), ("A-3", 0, None), ("A-2", 1, "A-3")]


def test_a_blocker_outside_the_rows_does_not_indent():
    rows = rows_of(
        {"key": "A-1", "blocked_by": ["B-1"]},
        {"key": "A-2", "blocked_by": ["B-1", "A-1"]},
    )

    assert shape_of(rows) == [("A-1", 0, None), ("A-2", 1, "A-1")]


def test_cycles_self_blocks_and_what_hangs_behind_them_are_each_listed_once():
    rows = rows_of(
        {"key": "A-1", "blocked_by": ["A-2"]},  # behind the cycle below
        {"key": "A-2", "blocked_by": ["A-3"]},
        {"key": "A-3", "blocked_by": ["A-2"]},
        {"key": "A-4", "blocked_by": ["A-4"]},
        {"key": "A-5", "blocked_by": ["A-4"]},
        {"key": "A-6"},
    )

    assert shape_of(rows) == [
        ("A-6", 0, None),
        ("A-2", 0, None),
        ("A-1", 1, "A-2"),
        ("A-3", 1, "A-2"),
        ("A-4", 0, None),
        ("A-5", 1, "A-4"),
    ]


def test_a_cycle_is_listed_after_the_cycle_that_blocks_it():
    rows = rows_of(
        {"key": "A", "blocked_by": ["B", "C"]},
        {"key": "B", "blocked_by": ["A"]},
        {"key": "C", "blocked_by": ["D"]},
        {"key": "D", "blocked_by": ["C"]},
    )

    assert shape_of(rows) == [("C", 0, None), ("D", 1, "C"), ("A", 0, None), ("B", 1, "A")]


def test_a_self_block_is_listed_after_the_self_block_that_blocks_it():
    rows = rows_of(
        {"key": "K0", "blocked_by": ["K0", "K1"]},
        {"key": "K1", "blocked_by": ["K1"]},
    )

    assert shape_of(rows) == [("K1", 0, None), ("K0", 0, None)]


def test_any_three_items_are_listed_once_with_a_blocker_above_as_parent():
    keys = ["A", "B", "C"]
    pairs = [(item, blocker) for item in keys for blocker in keys]
    for mask in range(2 ** len(pairs)):
        blockers = {key: [] for key in keys}
        for bit, (item, blocker) in enumerate(pairs):
            if mask >> bit & 1:
                blockers[item].append(blocker)
        shape = shape_of(rows_of(*({"key": k, "blocked_by": blockers[k]} for k in keys)))

        assert sorted(key for key, _, _ in shape) == keys
        above = {}
        for key, depth, parent in shape:
            if parent is None:
                assert depth == 0
            else:
                assert parent in blockers[key]
                assert depth == above[parent] + 1
            above[key] = depth


def test_a_chain_of_2000_blockers_is_ordered():
    links = [{"key": f"A-{n}", "blocked_by": [f"A-{n - 1}"]} for n in range(1, 2000 + 1)]
    rows = rows_of(*reversed(links), {"key": "A-0"})

    assert shape_of(rows) == [("A-0", 0, None)] + [
        (f"A-{n}", n, f"A-{n - 1}") for n in range(1, 2000 + 1)
    ]


def test_the_source_names_no_provider_and_no_status(tmp_path):
    assert find_forbidden_words(SOURCE) == []

    (tmp_path / "leak.py").write_text('STATUS = "In Progress"\n')
    assert find_forbidden_words(tmp_path) == [("leak.py", "In Progress")]

    (tmp_path / "leak.py").write_text("# synced from Linear\n")
    assert find_forbidden_words(tmp_path) == [("leak.py", "Linear")]

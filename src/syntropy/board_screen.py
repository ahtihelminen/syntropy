"""The board screen: open items by status. Enter starts work on one, escape goes back.

On an item the belt holds, o opens its job.
"""

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Input, Static

from syntropy import board
from syntropy.client import ClientError
from syntropy.item_screen import ItemScreen
from syntropy.job_screen import open_job

STATUS_CLASSES = 6
READING = "Reading the board…"
EMPTY_BOARD = "Nothing is open."
NOTHING_READY = "Nothing is ready to start."
NO_MATCH = "Nothing matches."
NO_READY_MATCH = "Nothing ready matches."
NO_PROJECT = "no project"
KEYS = "↑/↓  enter start  v view  t say  h hand  / find  r ready  u reload  esc back"
# A held item cannot be handed over, so o takes that place: the line has no room for both.
HELD_KEYS = KEYS.replace("h hand", "o job")


def line(text, classes, name=None):
    return Static(text, classes=classes, name=name, markup=False)


class BoardPlace:
    """Where the board was left, for the next time it is opened in this run."""

    key = None  # of the highlighted item
    ready_only = False


class BoardScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "back"),
        Binding("down,j", "next", "next", show=False),
        Binding("up,k", "previous", "previous", show=False),
        Binding("pageup", "page(-1)", show=False),
        Binding("pagedown", "page(1)", show=False),
        Binding("home", "jump(-1)", show=False),
        Binding("end", "jump(1)", show=False),
        Binding("enter", "start", "start"),
        Binding("v", "view", "view"),
        Binding("t", "tell", "say"),
        Binding("h", "hand_over", "hand over"),
        Binding("o", "open_job", "job"),
        Binding("slash", "find", "find"),
        Binding("r", "toggle_ready", "ready"),
        Binding("u", "reload", "reload"),
    ]

    def __init__(self, client, place):
        super().__init__()
        self.client = client
        self.place = place
        self.cursor = 0
        self.items = None  # until a read succeeds

    def compose(self):
        # Never focused: after a click it would take the page keys and leave the highlight behind.
        with VerticalScroll(id="board", can_focus=False):
            yield line(READING, "board-message")
        yield Input(placeholder="Find by key or title", id="find")
        yield line("", "board-notice")
        yield Static(KEYS, classes="key-hint", markup=False)

    def on_mount(self):
        self.start_reading()

    def start_reading(self):
        # A worker, so that escape still works while the command runs.
        self.reading = self.run_worker(self.read_items())

    def action_reload(self):
        # One read at a time, so that an older listing cannot arrive after a newer one.
        if self.reading.is_finished:
            self.start_reading()

    async def read_items(self):
        try:
            items = await self.client.items()
        except ClientError as error:
            one_line = " ".join(str(error).split())
            # What an earlier read listed stays; before that there is nothing to keep.
            if self.items is None:
                await self.query_one("#board").remove_children()
                await self.query_one("#board").mount(line(one_line, "board-message"))
            else:
                self.say(one_line)
            return
        self.say("")
        self.items = items
        await self.show_items()

    async def show_items(self):
        open_keys = {item.key for item in self.items}
        titles = {item.key: item.title for item in self.items}
        text = self.query_one("#find", Input).value.casefold()
        listed = [
            item
            for item in self.items
            if (item.ready or not self.place.ready_only)
            and (text in item.key.casefold() or text in item.title.casefold())
        ]
        widgets = []
        # Of all the items, so that a filter which leaves one project still names it.
        several = board.several_projects(self.items)
        projects = {}
        for item in listed:
            projects.setdefault(item.project if several else "", []).append(item)
        # Across the projects, so that a status has one colour on the whole board.
        statuses = list(dict.fromkeys(item.status for item in listed))
        for project, project_rows in projects.items():
            if several:
                widgets.append(line(project or NO_PROJECT, "board-project"))
            for status, groups in board.group_items(project_rows):
                status_class = f"status-{statuses.index(status) % STATUS_CLASSES}"
                widgets.append(line(status, f"board-heading {status_class}"))
                for group, group_rows in groups:
                    heading = f"{group} {titles[group]}" if group in titles else group
                    widgets.append(line(heading, f"board-group {status_class}"))
                    for item, depth, parent in board.tree(group_rows):
                        mark = "  " * (depth - 1) + "└ " if depth else ""
                        text = f"{mark}{item.key} {item.title}"
                        if item.epic:
                            text += "  epic"
                        if item.held:
                            text += "  on the belt"
                        elif item.agent:
                            text += "  for the belt"
                        # The tree already shows the parent; the other open blockers are named.
                        blockers = [k for k in item.blocked_by if k in open_keys and k != parent]
                        if blockers:
                            text += f"  ⊘ blocked by {', '.join(blockers)}"
                        if item.blocks:
                            text += f"  blocks {item.blocks}"
                        widgets.append(line(text, f"board-row {status_class}", item.key))
        if not listed:
            message = NOTHING_READY if self.items else EMPTY_BOARD
            if self.items and text:
                message = NO_READY_MATCH if self.place.ready_only else NO_MATCH
            widgets = [line(message, "board-message")]
        rows = self.rows()
        highlighted = rows[self.cursor].name if rows else self.place.key
        view = self.query_one("#board")
        # Locked, so that a key pressed during the first listing cannot list the rows twice.
        async with view.batch():
            await view.remove_children()
            await view.mount_all(widgets)
        keys = [row.name for row in self.rows()]
        self.cursor = keys.index(highlighted) if highlighted in keys else 0
        self.show_cursor()

    def rows(self):
        return list(self.query(".board-row"))

    def show_cursor(self):
        rows = self.rows()
        for position, row in enumerate(rows):
            row.set_class(position == self.cursor, "highlighted")
        # None without rows, so that the rows listed next start at the first.
        self.place.key = rows[self.cursor].name if rows else None
        if rows:
            rows[self.cursor].scroll_visible()
        item = self.highlighted_item()
        self.query_one(".key-hint", Static).update(HELD_KEYS if item and item.held else KEYS)

    def move(self, step):
        rows = self.rows()
        if not rows:
            return
        self.cursor = max(0, min(len(rows) - 1, self.cursor + step))
        self.show_cursor()
        self.say("")

    def say(self, text):
        self.query_one(".board-notice", Static).update(text)

    def highlighted_item(self):
        """The item on the highlighted row, None when there are no rows."""
        rows = self.rows()
        if not rows:
            return None
        # A reload can drop an item a moment before its row leaves the screen.
        return next((item for item in self.items if item.key == rows[self.cursor].name), None)

    def action_start(self):
        item = self.highlighted_item()
        if item:
            self.start(item)

    def start(self, item):
        if item.refusal:
            self.say(item.refusal)
            return
        self.app.pop_screen()
        self.app.call_later(self.app.open_item, item.key)

    def action_view(self):
        item = self.highlighted_item()
        if not item:
            return
        # The view dismisses itself with what to do; escape pops it and calls nothing.
        view = ItemScreen(self.client, item, self.items)
        actions = {"start": self.start, "tell": self.tell, "hand_over": self.hand_over}
        # view.item, because a reload in the view reads the item again.
        self.app.push_screen(view, lambda action: actions[action](view.item))

    def action_open_job(self):
        item = self.highlighted_item()
        if not item:
            return
        if not item.held:
            self.say(f"The belt does not hold {item.key}.")
            return
        # A worker, so that escape still works while the command runs.
        # Exclusive, so that a second press does not open a second job view;
        # in its own group, so that it does not cancel a reload.
        self.run_worker(open_job(self, item.key), group="job", exclusive=True)

    def action_tell(self):
        item = self.highlighted_item()
        if item:
            self.tell(item)

    def tell(self, item):
        """Leave the board so that the person can say what to do about the item."""
        app = self.app
        app.pop_screen()
        app.draft_for_operator(f"{item.key}: ")

    def action_hand_over(self):
        item = self.highlighted_item()
        if item:
            self.hand_over(item)

    def hand_over(self, item):
        """Leave the board and have the operator's agent hand the item to the belt."""
        if item.handover_refusal:
            self.say(item.handover_refusal)
            return
        app = self.app
        app.pop_screen()
        app.switch_to(0)
        app.operator.prompts.put_nowait(f"/conveyor:handover {item.key}")

    def action_find(self):
        field = self.query_one("#find", Input)
        field.display = True
        field.focus()

    def on_input_submitted(self, submitted):
        # An empty field has nothing to show, so it closes.
        submitted.input.display = bool(submitted.value)
        self.set_focus(None)

    def action_back(self):
        field = self.query_one("#find", Input)
        if not field.display:
            self.app.pop_screen()
            return
        self.set_focus(None)
        field.display = False
        field.value = ""  # on_input_changed lists the rows again

    async def action_toggle_ready(self):
        self.place.ready_only = not self.place.ready_only
        await self.filter_items()

    async def on_input_changed(self):
        await self.filter_items()

    async def filter_items(self):
        # Before the items arrive, or on an empty board, the message stays.
        if self.items:
            self.say("")
            await self.show_items()

    def action_next(self):
        self.move(1)

    def action_previous(self):
        self.move(-1)

    def action_page(self, step):
        self.move(step * self.query_one("#board").content_region.height)

    def action_jump(self, step):
        self.move(step * len(self.rows()))

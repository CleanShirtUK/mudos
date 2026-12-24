"""A press shows at once, and a failure is always said (as on the console)."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Gtk


def press(button: Gtk.Button, words: str = "") -> Callable[[], None]:
    """Say what the press is doing and take no second one. Returns what puts the
    button back; leave `words` empty for an icon button, which only goes quiet."""
    was = button.get_label()
    if words:
        button.set_label(words)
    button.set_sensitive(False)

    def back() -> None:
        # A refresh may have given it new words meanwhile: those stay.
        if words and button.get_label() == words:
            button.set_label(was or "")
        button.set_sensitive(True)
    return back


def under_way(jobs: list[dict] | None, game_id: str, kind: str = "install") -> bool:
    """Whether a job for the game is waiting or running."""
    return any(j.get("gameId") == game_id and j.get("kind", kind) == kind
               and j.get("state") in ("queued", "running") for j in jobs or [])


class Setting:
    """A switch or list whose place is a stored setting. It moves on the press;
    if the change does not take, it goes back to what is stored.

    `send(value, answered)` makes the change and hands the daemon's error (or
    None) to `answered`. Nothing is sent until the stored value has been shown."""

    def __init__(self, row, prop: str, send: Callable) -> None:
        self.row, self.prop, self.send = row, prop, send
        self.stored = None
        self._quiet = False
        row.connect(f"notify::{prop}", self._changed)

    def show(self, value, *, model=None) -> None:
        """What is stored, read from the daemon (with a list's new choices)."""
        self.stored = value
        self._quiet = True
        if model is not None:
            self.row.set_model(model)
        self.row.set_property(self.prop, value)
        self._quiet = False

    def _changed(self, *_args) -> None:
        if self._quiet or self.stored is None:
            return
        value = self.row.get_property(self.prop)

        def answered(err) -> None:
            if not err:
                self.stored = value
            elif self.row.get_property(self.prop) == value:   # not changed again since
                self.show(self.stored)
        self.send(value, answered)

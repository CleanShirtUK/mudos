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

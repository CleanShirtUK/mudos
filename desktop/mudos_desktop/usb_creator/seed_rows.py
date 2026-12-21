"""What the USB creator's account rows say (no GTK here, so it is testable)."""

from __future__ import annotations

from typing import Any

SOCIAL = (("discord", "Discord"), ("fluxer", "Fluxer"))


def social_row(net: dict[str, Any] | None) -> dict[str, Any]:
    """A social network's row from its ``social.overview`` entry:
    {visible, subtitle, label, sensitive, signed_in}. None: this build of the
    staging daemon has no such network."""
    if not net:
        return {"visible": False, "subtitle": "", "label": "Sign In", "sensitive": False, "signed_in": False}
    if net.get("id") == "fluxer":
        if net.get("signedIn"):
            name = str(net.get("account") or "")
            return {"visible": True, "subtitle": f"Signed in as {name} ✓" if name else "Signed in ✓",
                    "label": "Sign Out", "sensitive": True, "signed_in": True}
        return {"visible": True, "subtitle": "Not signed in", "label": "Sign In", "sensitive": True,
                "signed_in": False}
    state = net.get("state")
    if state == "ready":
        return {"visible": True, "subtitle": "Signed in ✓", "label": "Sign In", "sensitive": False,
                "signed_in": True}
    return {"visible": True, "subtitle": "Connecting…" if state == "checking" else "Not signed in",
            "label": "Sign In", "sensitive": True, "signed_in": False}


def handoff_toast(result: dict[str, Any], network: str) -> str:
    """What to tell the player once a browser sign-in (device handoff) starts."""
    code = str(result.get("code") or "")
    return f"Approve Mudos in your browser to sign in to {network}" + (f" — code {code}" if code else "")

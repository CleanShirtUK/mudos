"""Store downloads that met a passing network fault try again (P18).

A home connection that drops a few percent of packets times out a store's
first request now and then (Steam Deck UAT 2026-12-22: Ubisoft's Demux and
Xbox's user authentication); one more try a little later usually succeeds.
"""
from __future__ import annotations

import re

# Pauses before the second and third tries, in seconds.
PAUSES = (10.0, 30.0)

_TRANSIENT = re.compile(
    r"timed out|timeout|temporary failure in name resolution|name or service not known"
    r"|could not resolve|failed to lookup address|dns error|network is unreachable"
    r"|connection (?:reset|refused|aborted|closed)|broken pipe|error sending request"
    r"|tls handshake|unexpected eof|operation timed out",
    re.IGNORECASE)
# Not a network fault, however it is worded: trying again changes nothing.
_FINAL = re.compile(r"\b429\b|rate.?limit|too many requests|not enough free space|not logged in"
                    r"|not in your owned games|unauthori[sz]ed|forbidden", re.IGNORECASE)


def transient(output: str) -> bool:
    """Whether a failed download's output reads as a passing network fault."""
    text = output or ""
    return bool(_TRANSIENT.search(text)) and not _FINAL.search(text)


def retry_stage(attempt: int, pause: float) -> str:
    return f"Connection problem: trying again in {int(pause)} s (try {attempt + 1} of {len(PAUSES) + 1})"

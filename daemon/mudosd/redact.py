"""Take sign-ins out of text for a log, an error message or a log bundle.

The first rule is not to write them at all. This is the second net, for what
a store's own tool, a game or a web address brings with it: codes, tickets,
tokens, passwords, e-mail addresses and the query part of URLs. It works on
patterns, so it can miss a secret that looks like an ordinary word.
"""

from __future__ import annotations

import logging
import re

HIDDEN = "<hidden>"

# What names a secret, in JSON, settings, headers and command lines.
_NAMES = (r"(?:[\w-]*(?:password|passwd|passphrase|psk|secret|token|ticket|cookie|credential)s?"
          r"|session[_-]?id|sid|remid|api[_-]?key|sgdb[_-]?key|private[_-]?key"
          r"|auth(?:orization)?[_-]?(?:code|key)?|user[_-]?code|pin)")
_NAMED = re.compile(r"pass|psk|secret|token|ticket|cookie|credential|session|sid|remid|key|auth|code|pin")

# (what the text must have for the pattern to be worth trying, pattern, new):
# a log bundle is a few hundred thousand lines.
_RULES: list[tuple[str, re.Pattern[str], str]] = [
    # Launches before 24 Dec 2026 were logged with every argument. The game and
    # its folder stay; an argument list that was cut off goes to the line's end.
    ("mudosd.launcher: launch",
     re.compile(r"(mudosd\.launcher: launch (?:detached )?.*?: )\[(?:.*\]( \(cwd=[^\r\n]*\))|.*)"),
     r"\1" + HIDDEN + r"\2"),
    ("malformed launchargs", re.compile(r"(ignoring malformed launchArgs for ).*"), r"\1" + HIDDEN),
    # A whole private key.
    ("private key-----",
     re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL), HIDDEN),
    # user:password@host, then everything from ? or # on.
    (":/", re.compile(r"(?i)(?<![\w+.-])([a-z][a-z0-9+.-]{0,20}://)[^/\s@\"'<>]+@"), r"\1"),
    (":/", re.compile(r"(?i)(?<![\w+.-])([a-z][a-z0-9+.-]{0,20}:/{1,3}[^\s?#\"'<>]*)[?#][^\s\"'<>]*"), r"\1"),
    # Tokens by their own shape: JWT, "Bearer ...", Ubisoft's "ubi_v1 t=...".
    ("eyj", re.compile(r"\beyJ[\w-]+\.[\w-]+(?:\.[\w-]*)*"), HIDDEN),
    ("", re.compile(r"(?i)\b(bearer|basic|ubi_v1|rm_v1|ubi_2fa_v1)\s+(?:t=)?[\w.~+/=-]{8,}"), r"\1 " + HIDDEN),
    # "token": "...", also with its quotes escaped, or written by Python.
    ("named", re.compile(rf"(?i)(\\?[\"']{_NAMES}\\?[\"']\s*[:=]\s*)(\\?[\"']).*?\2"), rf"\1\2{HIDDEN}\2"),
    # token=..., token = ..., --token ..., +password ...
    ("named", re.compile(rf"(?i)(?<![\w-])({_NAMES}\s?=\s?)(?!{HIDDEN})[^\s,;&\"']+"), rf"\1{HIDDEN}"),
    # code=... outside an address. Not systemd's (code=exited) or an error's number.
    ("code=", re.compile(r"(?<![\w-])(code=)(?!0x|exited|killed|dumped|\d+\b|[A-Z_]+\b)[\w.~%+/-]{4,}"),
     r"\1" + HIDDEN),
    ("named", re.compile(rf"(?i)((?<![\w-])(?:--?|\+){_NAMES}[\s=]+)(?![-<])[^\s,;]+"), rf"\1{HIDDEN}"),
    # token: ... only when it cannot be a sentence ("Wrong password: try again").
    ("named", re.compile(rf"(?i)(?<![\w-])({_NAMES}:\s?)(?=[^\s,;]*\d)[^\s,;\"']{{6,}}"), rf"\1{HIDDEN}"),
    # The phone page's one-time links are keys in the path.
    ("/", re.compile(r"(/send/|/controller/(?=[\w-]{10}))[\w-]{6,}"), rf"\1{HIDDEN}"),
    # E-mail addresses. Not systemd's units (mudos-helper@remote-on.service).
    ("@", re.compile(r"(?i)(?<![\w.%+-])[a-z0-9][\w.%+-]*@(?:[a-z0-9-]+\.)+"
                     r"(?!(?:service|scope|socket|timer|slice|mount|automount|target|path|device|swap|conf|so)\b)"
                     r"[a-z]{2,}\b(?!\.[a-z])"), "<e-mail>"),
    # Any other long run of mixed letters and digits is a key of some kind.
    # Hex (builds, checksums, Epic's game ids) and C++ names (_ZN...) are not mixed.
    ("", re.compile(r"(?<![\w/+=.-])(?!_Z)(?=[\w-]{40})(?=[\w-]*[a-z])(?=[\w-]*[A-Z])(?=[\w-]*\d)[\w-]+={0,2}(?![\w/])"),
     HIDDEN),
    ("", re.compile(r"(?<![\w/+=.-])(?=[A-Za-z0-9+/]{60})(?=[a-zA-Z+/]*\d)(?=[a-z0-9+/]*[A-Z])[A-Za-z0-9+/]+={0,2}"
                    r"(?![\w/+=.-])"), HIDDEN),
]


def redact(text: str) -> str:
    low = text.lower()
    named = _NAMED.search(low) is not None
    for needs, pattern, new in _RULES:
        if named if needs == "named" else needs in low:
            text = pattern.sub(new, text)
    return text


class Formatter(logging.Formatter):
    """The service's log lines, tracebacks included."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))

"""RomM's device sync as RomM 5.4 and 5.5 behave (endpoints/saves.py,
endpoints/sync, handler/sync/comparison.py): stands in for saves._http, and
refuses what FastAPI refuses, a value in the wrong place or missing (422)."""
import hashlib
import io
import json
import re
import urllib.error
import urllib.parse
from datetime import UTC, datetime

# What each call takes: (method, path, in the address, in the body); * is needed.
CALLS = (
    ("POST", r"/api/devices", "", "name platform client client_version hostname sync_mode allow_existing"),
    ("POST", r"/api/sync/negotiate", "", "device_id* saves* rom_ids restore_unlisted emulators"),
    ("POST", r"/api/sync/sessions/(\d+)/complete", "", "operations_completed operations_failed"),
    ("POST", r"/api/saves", "rom_id* emulator slot device_id content_hash session_id overwrite autocleanup"
                            " autocleanup_limit", None),
    ("GET", r"/api/saves/(\d+)/content", "device_id session_id optimistic", ""),
    ("POST", r"/api/saves/(\d+)/downloaded", "", "device_id* content_hash"),
)


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


class RomM:
    def __init__(self):
        self.rows, self.syncs, self.now, self.log = [], {}, 1_700_000_000.0, []
        self.fails = {}         # {part of a path: HTTP error}
        self.device, self.known = "A", {"A", "B"}
        self.untracked, self.removed = set(), {}        # {(device, save id)}, {slot: {hash: when}}

    # What another console, or the player on RomM's own page, does.
    def put(self, text, slot="autosave", name="G.srm", device="B", at=None):
        self.now = at or self.now + 60
        data = text.encode() if isinstance(text, str) else text
        row = {"id": len(self.rows) + 11, "slot": slot, "file_name": name, "data": data,
               "content_hash": md5(data), "at": self.now}
        self.rows.append(row)
        self.syncs[device, row["id"]] = (row["at"], row["content_hash"], row["content_hash"])
        return row

    def delete(self, slot="autosave"):
        self.now += 60
        for row in [r for r in self.rows if r["slot"] == slot]:
            self.removed.setdefault(slot, {})[row["content_hash"]] = self.now
            row["slot"] = None          # its id is never used again

    def install_anew(self, device):
        """The same address, nothing in it; ``device`` is what it will name this console."""
        self.rows, self.syncs, self.known, self.device = [], {}, {"B"}, device

    def head(self, slot="autosave"):
        return max((r for r in self.rows if r["slot"] == slot), key=lambda r: r["at"], default=None)

    def text(self, slot="autosave"):
        return self.head(slot) and self.head(slot)["data"].decode()

    def http(self, url, data=None, headers=None, method=None, raw=False, timeout=60):
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))

        def refuse(code, why):
            raise urllib.error.HTTPError(url, code, why, {}, io.BytesIO(json.dumps({"detail": why}).encode()))
        for verb, pattern, in_address, in_body in CALLS:
            match = re.fullmatch(pattern, parts.path)
            if verb == method and match:
                break
        else:
            refuse(404, f"{method} {parts.path}")
        for part, code in self.fails.items():
            if part in parts.path:
                refuse(code, "told to fail")
        body = json.loads(data) if data and in_body is not None else {}
        for given, takes in ((query, in_address), (body, in_body or "")):
            # The real one ignores what it does not know; a test should not.
            if set(given) - set(takes.replace("*", "").split()) or \
                    {t[:-1] for t in takes.split() if t.endswith("*")} - set(given):
                refuse(422, f"{sorted(given)} for {takes}")
        what = parts.path.rsplit("/", 1)[1]
        self.log.append(what)
        if what == "devices":
            self.known.add(self.device)
            return {"device_id": self.device}
        device = body.get("device_id") or query.get("device_id")
        if what in ("negotiate", "saves") and device not in self.known:
            refuse(404, f"Device with ID {device} not found")
        if what == "negotiate":
            return {"session_id": 1, "operations": self.negotiate(body)}
        if what == "complete":
            return {}
        if what == "saves":
            return self.upload(query, data, refuse)
        row = next((r for r in self.rows if r["id"] == int(match[1])), None) or \
            refuse(404, f"Save with ID {match[1]} not found")
        if device and device not in self.known:
            refuse(404, f"Device with ID {device} not found")
        if what == "content":
            return row["data"]
        same = body.get("content_hash") == row["content_hash"]
        self.syncs[body["device_id"], row["id"]] = (row["at"], *([row["content_hash"]] * 2 if same else (None, None)))
        return {"id": row["id"]}

    def upload(self, query, data, refuse):
        name, content = re.search(rb'name="saveFile"; filename="([^\r\n]*)"\r\n.*?\r\n\r\n(.*)\r\n--', data, re.S).groups()
        head = self.head(query["slot"])
        if head and query.get("overwrite") != "true":
            seen = self.syncs.get((query["device_id"], head["id"]))
            if not seen or seen[0] < head["at"]:
                refuse(409, "Slot has a newer save since your last sync")
        row = self.put(content, query["slot"], name.decode(), query["device_id"])
        return {k: row[k] for k in ("id", "slot", "file_name", "content_hash")}

    def negotiate(self, body):
        ops, listed = [], set()
        for mine in body["saves"]:
            listed.add(mine["slot"])
            row = self.head(mine["slot"])
            at = datetime.fromisoformat(mine["updated_at"]).timestamp()
            # An unplayed copy of a version since deleted on RomM.
            old = at <= self.removed.get(mine["slot"], {}).get(mine["content_hash"], 0)
            if not row:
                ops.append({"action": "delete" if old else "upload", "save_id": None, "slot": mine["slot"], "file_name": mine["file_name"]})
                continue
            seen = self.syncs.get((body["device_id"], row["id"]))
            if (body["device_id"], row["id"]) in self.untracked:
                # Without RomM's hash or date, whether the save is the same or not.
                ops.append({"action": "no_op", "save_id": row["id"], "slot": row["slot"],
                            "file_name": row["file_name"], "reason": "Save is untracked on this device"})
                continue
            action, reason = self.compare(mine["content_hash"], at, row, seen)
            if old and action != "no_op":
                action, reason = "download", "Client holds a version removed on the server"
            ops.append(self.op(row, action, reason))
        for slot in {r["slot"] for r in self.rows if r["slot"]} - listed:
            row = self.head(slot)
            if (body["device_id"], row["id"]) in self.untracked:
                continue
            seen = self.syncs.get((body["device_id"], row["id"]))
            if not seen or row["at"] > seen[0] or body.get("restore_unlisted"):
                ops.append(self.op(row, "download", "Save exists on server but not on client"))
        return ops

    @staticmethod
    def op(row, action, reason):
        return {"action": action, "save_id": row["id"], "slot": row["slot"], "file_name": row["file_name"],
                "server_updated_at": datetime.fromtimestamp(row["at"], UTC).isoformat(),
                "server_content_hash": row["content_hash"], "reason": reason}

    @staticmethod
    def compare(here, at, row, seen):
        if here == row["content_hash"]:
            return "no_op", "Content is identical"
        if seen:
            mine = at > seen[0] and here != seen[1]
            theirs = row["at"] > seen[0] and row["content_hash"] != seen[2]
            action = "conflict" if mine and theirs else "upload" if mine else "download" if theirs else "no_op"
            return action, "since last sync"
        if at == row["at"]:
            return "conflict", "Same timestamp but different content"
        return "upload" if at > row["at"] else "download", "(no sync history)"

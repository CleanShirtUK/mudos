"""Phone approval for optional Home Saves destinations. No browser on the console.

Device codes, app passwords and tokens stay inside the daemon. A deployment
opts in with home-saves/clients.json. See docs/home-saves-cloud.md.
"""
from __future__ import annotations

import asyncio
import base64
import datetime
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from . import procutil
from .rpc import RpcError

NAMES = {"drive": "Google Drive", "dropbox": "Dropbox", "onedrive": "OneDrive",
         "nextcloud": "Nextcloud", "webdav": "WebDAV"}
MS = "https://login.microsoftonline.com/common/oauth2/v2.0/"
GOOGLE = "https://oauth2.googleapis.com/"
DEVICE = "urn:ietf:params:oauth:grant-type:device_code"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def https(url, origin=None):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or any(c.isspace() for c in url) or "\\" in url or parsed.fragment
            or (origin and parsed.netloc != urllib.parse.urlsplit(origin).netloc)):
        raise RpcError("Use an HTTPS address on the same server.")
    return url


def request(url, form=None, bearer=""):
    headers = {"User-Agent": "mudos", "Accept": "application/json"}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(https(url), data=data, headers=headers)
    try:
        response = urllib.request.build_opener(NoRedirect).open(req, timeout=15)
    except urllib.error.HTTPError as err:
        if err.code == 404 and url.endswith("/login/v2/poll"):
            err.close()
            return {"error": "authorization_pending"}
        if err.code not in (400, 403, 428, 429):
            err.close()
            raise RpcError("The service refused the request.") from None
        response = err
    with response:
        try:
            return json.loads(response.read(131072))
        except ValueError:
            raise RpcError("The service refused the request.") from None


def field(value):
    if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
        raise RpcError("The service returned incomplete sign-in details.")
    return value


class Login:
    def __init__(self, kind, client, rclone):
        self.kind = kind
        self.client = client
        self.rclone = rclone
        self.deadline = time.monotonic() + 600
        self.interval = 5
        self.next_poll = 0
        self.private = {}

    async def start(self, address="", user="", password=""):
        if self.kind in ("webdav", "nextcloud"):
            self.address = https(address.strip().rstrip("/"))
            if urllib.parse.urlsplit(self.address).query:
                raise RpcError("Enter the server address without a query string.")
            if self.kind == "webdav":
                self.private = {"loginName": field(user), "appPassword": field(password)}
                return {}
            result = await asyncio.to_thread(request, self.address + "/index.php/login/v2", {})
            self.endpoint = https(result["poll"]["endpoint"], self.address)
            self.private = {"token": field(result["poll"]["token"])}
            return {"url": https(result["login"], self.address)}
        client_id = field(self.client["clientId"])
        if self.kind == "dropbox":
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            self.private = {"code_verifier": verifier, "grant_type": "authorization_code", "client_id": client_id}
            return {"url": "https://www.dropbox.com/oauth2/authorize?" + urllib.parse.urlencode({
                "client_id": client_id, "token_access_type": "offline", "response_type": "code",
                "code_challenge_method": "S256", "code_challenge": challenge}), "enterCode": True}
        google = self.kind == "drive"
        result = await asyncio.to_thread(request, GOOGLE + "device/code" if google else MS + "devicecode",
                                         {"client_id": client_id, "scope": "https://www.googleapis.com/auth/drive.file"
                                          if google else "offline_access Files.ReadWrite"})
        self.interval = max(5, int(result.get("interval", 5)))
        self.deadline = time.monotonic() + min(900, int(result["expires_in"]))
        self.private = {"grant_type": DEVICE, "device_code": field(result["device_code"]), "client_id": client_id}
        if google:
            self.private["client_secret"] = field(self.client["clientSecret"])
        return {"url": https(result.get("verification_uri") or result["verification_url"]),
                "code": field(result["user_code"])}

    async def poll(self, code=""):
        now = time.monotonic()
        if now >= self.deadline:
            raise RpcError("The sign-in code expired. Start again.")
        if now < self.next_poll:
            return None
        self.next_poll = now + self.interval
        if self.kind == "webdav":
            result = self.private
        elif self.kind == "nextcloud":
            result = await asyncio.to_thread(request, self.endpoint, self.private)
        elif self.kind == "dropbox":
            if not code.strip():
                return None
            result = await asyncio.to_thread(request, "https://api.dropboxapi.com/oauth2/token",
                                             dict(self.private, code=code.strip()))
        else:
            result = await asyncio.to_thread(request, (GOOGLE if self.kind == "drive" else MS) + "token", self.private)
        if result.get("error") == "slow_down":
            self.interval += 5
            self.next_poll = now + self.interval
            return None
        if result.get("error") == "authorization_pending":
            return None
        if result.get("error"):
            raise RpcError("Sign-in was declined or expired. Start again.")
        if self.kind in ("webdav", "nextcloud"):
            user = field(result["loginName"])
            password = field(result["appPassword"])
            obscured = await procutil.run([self.rclone, "obscure", "-"], input=password.encode(), timeout=10)
            url = self.address
            if self.kind == "nextcloud":
                url += "/remote.php/dav/files/" + urllib.parse.quote(user, safe="") + "/"
            return {"type": "webdav", "vendor": "nextcloud" if self.kind == "nextcloud" else "other",
                    "url": url, "user": user, "pass": field(obscured.strip())}
        expiry = datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=int(result["expires_in"]))
        token = {"access_token": field(result["access_token"]), "token_type": "Bearer",
                 "refresh_token": field(result["refresh_token"]), "expiry": expiry.isoformat()}
        fields = {"type": self.kind, "client_id": self.private["client_id"], "token": json.dumps(token)}
        if self.kind == "drive":
            fields.update(scope="drive.file", client_secret=self.private["client_secret"])
        elif self.kind == "onedrive":
            drive = await asyncio.to_thread(request, "https://graph.microsoft.com/v1.0/me/drive",
                                            bearer=token["access_token"])
            fields.update(drive_id=field(drive["id"]), drive_type=field(drive["driveType"]))
        return fields

"""Friends from every network in one list: Steam, Discord, Epic and GOG.

Each network is reached through the console's existing sign-in to it:
  Steam    Aurelia's own connection (friends, chat, game invites); its calls go
           through the Steam provider, so they stop when Steam turns a logon
           away (see SteamProvider.rejected).
  Discord  Discord's Social SDK, through the mudos-discord bridge (friends,
           presence, direct messages), once a Discord application is set up.
  Epic     legendary's session against Epic's friends service: the list and
           when each friend was last online (live presence is on Epic's XMPP).
  GOG      gogdl's session against GOG's chat service: the list only.

The list is polled in the background (faster while the page is open) and the
shell is told about changes: friends coming online or starting a game,
messages and invites, which it shows as toasts, also over a running game.
Messages are only kept by the networks themselves; read markers are ours.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .providers.base import ProviderError
from .rpc import RpcError

log = logging.getLogger(__name__)

POLL = 90.0            # seconds between checks in the background
POLL_WATCHED = 20.0    # ... while the social page is on screen
EPIC_FRIENDS = "https://friends-public-service-prod.ol.epicgames.com/friends/api/v1/{}/summary"
EPIC_LAST_ONLINE = "https://presence-public-service-prod.ol.epicgames.com/presence/api/v1/_/{}/last-online"
EPIC_ACCOUNTS = "https://account-public-service-prod.ol.epicgames.com/account/api/public/account?"
GOG_FRIENDS = "https://chat.gog.com/users/{}/friends"
# Public Steam data (no account): a game's name, a profile's picture.
STEAM_APP = "https://store.steampowered.com/api/appdetails?appids={}&filters=basic"
STEAM_PROFILE = "https://steamcommunity.com/profiles/{}/?xml=1"
AVATAR_TTL = 24 * 3600
RECENT = 15 * 60       # Epic: "last online" this recent counts as online
STATES = ("ingame", "online", "away", "offline")
# Steam persona states (EPersonaState): 0 offline, 1 online, 2 busy, 3 away,
# 4 snooze, 5 looking to trade, 6 looking to play, 7 invisible.
STEAM_STATES = {0: "offline", 1: "online", 2: "away", 3: "away", 4: "away", 5: "online", 6: "online", 7: "offline"}


def friend(network: str, fid: str, name: str, *, state: str = "offline", game: str = "", app_id: str = "",
           avatar: str = "", last_seen: float = 0.0, can_chat: bool = False, can_invite: bool = False,
           joinable: bool = False) -> dict:
    return {"key": f"{network}:{fid}", "network": network, "id": fid, "name": name or "Someone",
            "state": state if state in STATES else "offline", "game": game, "appId": app_id,
            "gameId": "", "avatar": avatar, "lastSeen": last_seen, "unread": 0,
            "lastMessageAt": 0.0, "lastMessagePreview": "",
            "canChat": can_chat, "canInvite": can_invite, "joinable": joinable}


def _pick(d: dict, *names: str, default: Any = "") -> Any:
    for n in names:
        if d.get(n) not in (None, ""):
            return d[n]
    return default


def _time(value: Any) -> float:
    """Unix seconds from a number (s or ms) or an ISO 8601 string."""
    if isinstance(value, (int, float)):
        return float(value) / (1000 if value > 1e12 else 1)
    if isinstance(value, str) and value:
        from datetime import datetime
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _get_json(url: str, token: str, scheme: str = "bearer") -> Any:
    req = urllib.request.Request(url, headers={"Authorization": f"{scheme} {token}", "User-Agent": "mudos",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def _get_public(url: str, as_json: bool = True) -> Any:
    """A public page: no account, no cookies."""
    req = urllib.request.Request(url, headers={"User-Agent": "mudos", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = resp.read()
    return json.loads(body) if as_json else body.decode(errors="replace")


class History(list):
    """Messages, and whether the service has older ones."""

    def __init__(self, messages=(), more: bool = False) -> None:
        super().__init__(messages)
        self.more = more


# ---- networks ------------------------------------------------------------------
class NetworkMissing(Exception):
    """This build has no way to reach the network: it is left out quietly."""

class Network:
    id = ""
    name = ""
    chat = False

    def __init__(self, social: Social) -> None:
        self.social = social
        self.ctx = social.ctx
        self.state = "checking"      # checking (not asked yet) | signedOut | ready | error | setup
        self.message = ""

    def provider(self):
        return self.ctx.library.providers.get(self.id)

    def signed_in(self) -> bool:
        p = self.provider()
        return bool(p and p.has_credentials())

    def connecting(self) -> bool:
        return False

    async def friends(self) -> list[dict]:
        return []

    # How far back the service itself goes, for the top of a conversation.
    keeps = ""

    async def history(self, fid: str, limit: int = 50) -> "History":
        """The newest `limit` messages either of you sent, from any device."""
        raise RpcError(f"{self.name} chat is not available here")

    async def send(self, fid: str, text: str) -> None:
        raise RpcError(f"{self.name} chat is not available here")

    async def invite(self, fid: str, game: dict) -> None:
        raise RpcError(f"{self.name} invites are not available here")

    def status(self) -> dict:
        return {"id": self.id, "name": self.name, "state": self.state, "message": self.message, "chat": self.chat}

    async def close(self) -> None:
        """The daemon is stopping: end any helper process of this network."""
        return


class SteamNetwork(Network):
    id, name, chat = "steam", "Steam", True

    def __init__(self, social: Social) -> None:
        super().__init__(social)
        self._app_names: dict[str, str] = {}
        self._avatars_path = social.ctx.paths.data / "steam-avatars.json"
        try:
            self._avatars: dict[str, dict] = json.loads(self._avatars_path.read_text())
        except (OSError, ValueError):
            self._avatars = {}
        self._avatar_task: asyncio.Task | None = None
        self._live: asyncio.subprocess.Process | None = None
        self._live_id = ""
        self._live_task: asyncio.Task | None = None

    def signed_in(self) -> bool:
        p = self.provider()
        return bool(p and p.has_credentials() and not p.rejected())

    async def friends(self) -> list[dict]:
        rows = await self.provider()._json("friends", "list", timeout=60)
        if isinstance(rows, dict):
            rows = _pick(rows, "friends", "items", "results", default=[])
        out = []
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict):
                continue
            relation = str(_pick(r, "relationship", "relation", default="friend")).lower()
            if relation not in ("friend", "3", ""):
                continue    # pending requests and blocked users are not friends yet
            fid = str(_pick(r, "steam_id", "steamid", "steam_id64", "id"))
            state = _pick(r, "persona_state", "state", "status", default=0)
            state = STEAM_STATES.get(state, "offline") if isinstance(state, int) else str(state).lower()
            state = {"busy": "away", "snooze": "away", "invisible": "offline"}.get(state, state)
            game = str(_pick(r, "game_name", "game", "playing", "game_extra_info"))
            app = str(_pick(r, "game_app_id", "app_id", "appid", "game_id", default=""))
            if app in ("0", "None"):
                app = ""
            if game or app:
                state = "ingame"
            if app and not game:
                game = await self._app_name(app)
            out.append(friend("steam", fid, str(_pick(r, "persona_name", "name", "persona", "nickname")),
                              state=state, game=game, app_id=app,
                              avatar=str(_pick(r, "avatar_url", "avatar_full", "avatar_medium", "avatar"))
                              or self._avatars.get(fid, {}).get("url", ""),
                              last_seen=_time(_pick(r, "last_logoff", "last_seen", "last_online", default=0)),
                              can_chat=True, can_invite=True, joinable=bool(app)))
        stale = [f["id"] for f in out if time.time() - self._avatars.get(f["id"], {}).get("at", 0) > AVATAR_TTL]
        if stale and not (self._avatar_task and not self._avatar_task.done()):
            self._avatar_task = asyncio.get_running_loop().create_task(self._fetch_avatars(stale))
        return out

    async def _app_name(self, app: str) -> str:
        """A game's name from Steam's public store data (Aurelia gives only its id)."""
        if app not in self._app_names:
            try:
                data = await asyncio.to_thread(_get_public, STEAM_APP.format(app))
                self._app_names[app] = str((((data or {}).get(app) or {}).get("data") or {}).get("name") or "")
            except (urllib.error.URLError, OSError, ValueError):
                return ""
        return self._app_names[app]

    async def _fetch_avatars(self, ids: list[str]) -> None:
        """Profile pictures from public profiles, slowly, once a day each."""
        import re
        for fid in ids:
            url = ""
            try:
                xml = await asyncio.to_thread(_get_public, STEAM_PROFILE.format(fid), False)
                m = re.search(r"<avatarMedium><!\[CDATA\[(https://[^\]]+)\]\]>", xml or "")
                url = m.group(1) if m else ""
            except (urllib.error.URLError, OSError, ValueError):
                pass
            self._avatars[fid] = {"url": url, "at": time.time()}
            await asyncio.sleep(1.5)
        try:
            self._avatars_path.write_text(json.dumps(self._avatars))
        except OSError:
            pass
        self.social.changed()

    keeps = "Steam gives no messages from before this."

    async def history(self, fid: str, limit: int = 50) -> "History":
        rows = await self.provider()._json("chat", "history", fid, "-n", str(limit), timeout=60)
        if isinstance(rows, dict):
            rows = _pick(rows, "messages", "items", "history", default=[])
        rows = rows or []
        return History((m for m in (self._message(r, fid) for r in rows if isinstance(r, dict)) if m), more=len(rows) >= limit)

    @staticmethod
    def _message(r: dict, fid: str) -> dict | None:
        text = str(_pick(r, "message", "text", "body"))
        if not text:
            return None
        sender = str(_pick(r, "from", "sender", "steam_id", "author", "accountid", default=""))
        mine = r.get("outgoing") if isinstance(r.get("outgoing"), bool) else \
            r.get("from_me") if isinstance(r.get("from_me"), bool) else (sender not in ("", fid) and not sender.endswith(fid[-8:]))
        return {"mine": bool(mine), "text": text,
                "time": _time(_pick(r, "timestamp", "time", "sent", "rtime32_server_timestamp", default=0))}

    async def send(self, fid: str, text: str) -> None:
        if self._live and self._live_id == fid and self._live.stdin and self._live.returncode is None:
            self._live.stdin.write((text.replace("\n", " ") + "\n").encode())
            await self._live.stdin.drain()
            return
        await self.provider()._json("chat", "send", fid, text, timeout=60)

    async def invite(self, fid: str, game: dict) -> None:
        app = str((game.get("extra") or {}).get("appId") or "")
        if game.get("provider") != "steam" or not app:
            raise RpcError("Steam invites are for Steam games: start one first.")
        await self.provider()._json("chat", "invite", fid, "--app", app, timeout=60)

    # A live conversation: incoming messages arrive as they are sent.
    async def open(self, fid: str) -> None:
        if self._live_id == fid and self._live and self._live.returncode is None:
            return
        await self.close()
        p = self.provider()
        if not self.signed_in():
            return
        await p._ensure_ready()
        self._live_id = fid
        self._live = await asyncio.create_subprocess_exec(
            p.exe, "--json", "chat", "open", fid, env={**__import__("os").environ, **p._env()},
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        self._live_task = asyncio.create_task(self._follow(self._live, fid))

    async def _follow(self, proc: asyncio.subprocess.Process, fid: str) -> None:
        assert proc.stdout is not None
        while line := await proc.stdout.readline():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("event") if isinstance(event, dict) else None
            if kind in ("message", "echo", "chat_message", "incoming"):
                msg = self._message(event, fid)
                if msg:
                    if kind == "echo":
                        msg["mine"] = True
                    if not msg.get("time"):
                        msg["time"] = time.time()
                    self.social.incoming("steam", fid, msg, live=True)
            elif kind == "typing":
                self.ctx.rpc.notify("social.typing", {"key": f"steam:{fid}"})
            elif kind == "game_invite":
                self.social.invited("steam", fid, str(_pick(event, "game_name", "game", "app_id")))
            elif kind:
                log.debug("social: steam live event ignored: %s", kind)
        await proc.wait()

    async def close(self) -> None:
        proc, self._live, self._live_id = self._live, None, ""
        if proc and proc.returncode is None:
            if proc.stdin:
                proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                proc.terminate()


class DesktopSteamNetwork(Network):
    """The host Steam client has Web API presence, without the console chat helper."""
    id, name = "steam", "Steam"

    def signed_in(self) -> bool:
        cfg = self.provider()._config()
        if not cfg["apiKey"] or not cfg["steamId"]:
            self.state = "setup"
            self.message = "Add a Steam Web API key and Steam ID in Mudos Desktop settings to see friends."
            return False
        return True

    async def friends(self) -> list[dict]:
        return await asyncio.to_thread(self._friends, self.provider()._config())

    @staticmethod
    def _friends(cfg: dict) -> list[dict]:
        def fetch(method: str, **params: str) -> dict:
            query = urllib.parse.urlencode({"key": cfg["apiKey"], **params})
            try:
                return _get_public(f"https://api.steampowered.com/{method}/?{query}")
            except urllib.error.HTTPError as err:
                raise ProviderError("Check your Steam Web API key, Steam ID and friends list privacy.") from err

        data = fetch("ISteamUser/GetFriendList/v1", steamid=cfg["steamId"], relationship="friend")
        ids = [row["steamid"] for row in data["friendslist"]["friends"]]
        out = []
        for i in range(0, len(ids), 100):
            data = fetch("ISteamUser/GetPlayerSummaries/v2", steamids=",".join(ids[i:i + 100]))
            for player in data["response"]["players"]:
                app = str(player.get("gameid") or "")
                state = STEAM_STATES.get(player.get("personastate"), "offline")
                out.append(friend("steam", player["steamid"], player.get("personaname", ""),
                                  state="ingame" if app else state, game=player.get("gameextrainfo", ""),
                                  app_id=app, avatar=player.get("avatarfull", ""),
                                  last_seen=_time(player.get("lastlogoff")), joinable=bool(app)))
        return out


class EpicNetwork(Network):
    id, name = "epic", "Epic"

    def __init__(self, social: Social) -> None:
        super().__init__(social)
        self._names: dict[str, str] = {}

    async def friends(self) -> list[dict]:
        session = await self.provider().session()
        me, token = session.get("account_id"), session.get("access_token")
        if not me or not token:
            return []
        summary = await asyncio.to_thread(_get_json, EPIC_FRIENDS.format(me), token)
        rows = [r for r in (summary or {}).get("friends", []) if r.get("accountId")]
        ids = [r["accountId"] for r in rows]
        missing = [i for i in ids if i not in self._names]
        for start in range(0, len(missing), 100):
            query = urllib.parse.urlencode([("accountId", i) for i in missing[start:start + 100]])
            for acc in await asyncio.to_thread(_get_json, EPIC_ACCOUNTS + query, token) or []:
                name = acc.get("displayName") or next(
                    (x.get("displayName") for x in (acc.get("externalAuths") or {}).values() if x.get("displayName")), "")
                self._names[acc.get("id", "")] = name
        try:
            seen = await asyncio.to_thread(_get_json, EPIC_LAST_ONLINE.format(me), token) or {}
        except urllib.error.URLError:
            seen = {}
        now = time.time()
        out = []
        for r in rows:
            fid = r["accountId"]
            last = max((_time(x.get("last_online")) for x in seen.get(fid, [])), default=0.0)
            out.append(friend("epic", fid, r.get("alias") or self._names.get(fid, ""),
                              state="online" if last and now - last < RECENT else "offline", last_seen=last))
        return out


class GogNetwork(Network):
    id, name = "gog", "GOG"
    _refused = ""       # the token GOG's chat service turned away: not asked with it again

    async def _list(self, uid: str) -> Any:
        p = self.provider()
        token = await p._token()
        for _ in range(2):
            if token == self._refused:
                break
            try:
                return await asyncio.to_thread(_get_json, GOG_FRIENDS.format(uid), token, "Bearer")
            except urllib.error.HTTPError as err:
                if err.code not in (401, 403):
                    raise
                log.info("GOG's chat service answered %s", err.code)
                self._refused, token = token, await p.fresh_token()
        raise ProviderError("GOG did not give the console your friends list. Your games are not affected.")

    async def friends(self) -> list[dict]:
        uid = self.provider().user_id()
        if not uid:
            raise ProviderError("GOG did not say which account this is. Sign out of GOG, then sign in again.")
        data = await self._list(uid)
        out = []
        for r in (data or {}).get("items", []):
            user = r.get("user") if isinstance(r.get("user"), dict) else r
            fid = str(_pick(user, "id", "user_id", "galaxy_user_id"))
            if fid:
                out.append(friend("gog", fid, str(_pick(user, "username", "name")),
                                  avatar=str(_pick(user, "avatar", "image"))))
        return out


class DiscordNetwork(Network):
    """Through the mudos-discord bridge (Discord's Social SDK); see discord.py."""
    id, name, chat = "discord", "Discord", True

    def __init__(self, social: Social) -> None:
        super().__init__(social)
        from .discord import DiscordBridge
        self.bridge = DiscordBridge(social.ctx, self)
        if not self.bridge.exe:
            # Built without Discord's SDK: not offered at all, rather than as
            # a sign-in that can never work.
            raise NetworkMissing("no mudos-discord helper in this build")

    def provider(self):
        return None

    def signed_in(self) -> bool:
        return self.bridge.signed_in()

    async def close(self) -> None:
        await self.bridge.close()

    def connecting(self) -> bool:
        return self.bridge.connecting()

    async def friends(self) -> list[dict]:
        return await self.bridge.friends()

    # (Discord's own limit for apps: 72 hours, 200 messages.)
    keeps = "Discord only gives apps the last 3 days."

    async def history(self, fid: str, limit: int = 50) -> "History":
        rows = await self.bridge.history(fid, min(limit, 200))
        return History(rows, more=len(rows) >= limit and limit < 200)

    async def send(self, fid: str, text: str) -> None:
        await self.bridge.send(fid, text)

    def status(self) -> dict:
        s = super().status()
        s.update(self.bridge.status())
        return s


# ---- the list --------------------------------------------------------------------
class Social:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.networks: dict[str, Network] = {}
        from .fluxer import FluxerNetwork
        steam = DesktopSteamNetwork if getattr(ctx, "mode", "") == "desktop" else SteamNetwork
        for cls in (steam, DiscordNetwork, FluxerNetwork, EpicNetwork, GogNetwork):
            try:
                net = cls(self)
            except NetworkMissing as err:
                log.info("social: %s not offered: %s", cls.name, err)
                continue
            except Exception as err:  # noqa: BLE001 - one network missing is no reason to lose the rest
                log.warning("social: %s unavailable: %s", cls.name, err)
                continue
            self.networks[net.id] = net
        self._friends: dict[str, dict] = {}
        self._known = False             # first poll done: changes after it are news
        self._watched = 0.0             # page on screen until this time
        self._open = ""                 # conversation on screen
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        # Before the first Friends watch on Desktop, sign-ins still need
        # a one-off refresh to close their dialogs.
        self._once: asyncio.Task | None = None
        self._once_again = False
        self._state_path = ctx.paths.data / "social.json"
        try:
            self._state = json.loads(self._state_path.read_text())
        except (OSError, ValueError):
            self._state = {}
        self._state.setdefault("read", {})      # key -> time of the last message read
        self._state.setdefault("unread", {})    # key -> count of messages not yet seen
        self._state.setdefault("recent", {})    # key -> {"at": timestamp, "preview": text}

    def _record_recent(self, key: str, ts: float, preview: str = "") -> None:
        now = ts if ts and ts > 0 else time.time()
        rec = self._state["recent"].get(key) or {}
        prev_at = float(rec.get("at") or 0.0)
        if now >= prev_at or not rec:
            rec = {"at": now, "preview": (preview or rec.get("preview") or "")[:120]}
            self._state["recent"][key] = rec
            if key in self._friends:
                self._friends[key]["lastMessageAt"] = rec["at"]
                self._friends[key]["lastMessagePreview"] = rec["preview"]

    async def close(self) -> None:
        """The daemon is stopping (B25): no helper (Steam's live chat, the
        mudos-discord bridge) may outlive it. On the console systemd would end
        them anyway; Mudos Desktop's daemons have no such guard."""
        tasks = [task for task in (getattr(self, "_task", None), getattr(self, "_once", None)) if task and not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._task = self._once = None

        async def one(net: Network) -> None:
            try:
                await asyncio.wait_for(net.close(), 8)
            except Exception as err:  # noqa: BLE001 - stopping goes on
                log.warning("social: closing %s: %s", net.id, err)
        await asyncio.gather(*(one(n) for n in list(self.networks.values())))

    def start(self) -> None:
        if not self._task:
            self._task = asyncio.get_running_loop().create_task(self._loop())

    def _save(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(json.dumps(self._state))
        except OSError as err:
            log.warning("social: cannot save read markers: %s", err)

    async def _loop(self) -> None:
        # After the library's own start-up checks, unless the page asks sooner.
        try:
            await asyncio.wait_for(self._wake.wait(), 20)
        except TimeoutError:
            pass
        while True:
            self._wake.clear()
            try:
                await self.refresh()
            except Exception:
                log.exception("social: refresh failed")
            interval = POLL_WATCHED if time.monotonic() < self._watched else POLL
            try:
                await asyncio.wait_for(self._wake.wait(), interval)
            except TimeoutError:
                pass

    async def refresh(self) -> None:
        async with self._lock:
            found: dict[str, dict] = {}
            for net in self.networks.values():
                try:
                    signed_in = net.signed_in()
                except Exception as err:  # one unavailable account must not block other networks
                    log.warning("social: %s account check failed: %s", net.id, type(err).__name__)
                    net.state, net.message = "error", f"Could not check {net.name} sign-in."
                    continue
                if not signed_in:
                    if net.connecting():
                        net.state, net.message = "checking", ""
                    elif net.state != "setup":
                        net.state, net.message = "signedOut", ""
                    # keep nothing from a network we are no longer signed in to
                    continue
                try:
                    rows = await net.friends()
                    net.state, net.message = "ready", ""
                except (ProviderError, RpcError, urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as err:
                    net.state = "error"
                    net.message = str(err)[:200] if isinstance(err, (ProviderError, RpcError)) \
                        else f"{net.name} did not answer. The console asks again by itself."
                    log.info("social: %s friends unavailable: %s", net.name, str(err)[:200])
                    # a passing failure keeps what we knew
                    rows = [f for f in self._friends.values() if f["network"] == net.id]
                for f in rows:
                    found[f["key"]] = f
            self._match_games(found)
            await self._share_playing()
            for key, f in found.items():
                f["unread"] = int(self._state["unread"].get(key, 0))
                rec = self._state["recent"].get(key) or {}
                f["lastMessageAt"] = float(rec.get("at") or 0.0)
                f["lastMessagePreview"] = str(rec.get("preview") or "")
            if self._known:
                self._announce(self._friends, found)
            self._friends, self._known = found, True
        self.ctx.rpc.notify("social.changed", self.overview())

    async def _share_playing(self) -> None:
        """Show Discord friends what is being played here (rich presence)."""
        net = self.networks.get("discord")
        if not isinstance(net, DiscordNetwork) or not net.bridge._signed_in:
            return
        current = self.ctx.launcher.current if self.ctx.launcher else None
        title = ""
        if current:
            try:
                title = self.ctx.library.game(current["gameId"]).get("title", "")
            except Exception:  # noqa: BLE001 - a game gone from the library mid-play
                title = ""
        await net.bridge.set_playing(title)

    def _match_games(self, friends: dict[str, dict]) -> None:
        """A friend's game, when it is in the player's library: id and whether installed."""
        games = {}
        try:
            for g in self.ctx.db.games("steam"):
                app = str((g.get("extra") or {}).get("appId") or "")
                if g.get("provider") == "steam" and app:
                    games[app] = g
        except Exception:  # noqa: BLE001 - the list works without it
            return
        for f in friends.values():
            g = games.get(f["appId"]) if f["appId"] else None
            if g:
                f["gameId"] = g["id"]
                f["owned"], f["installed"] = True, bool(g.get("installed"))
                f["game"] = f["game"] or g.get("title", "")

    def _announce(self, before: dict, after: dict) -> None:
        for key, f in after.items():
            if f["network"] == "epic":
                continue    # Epic's "online" is a guess from last-online: no toasts for it
            old = before.get(key)
            if not old:
                continue
            if f["state"] == "ingame" and (old["state"] != "ingame" or old["game"] != f["game"]) and f["game"]:
                self.ctx.rpc.notify("social.toast", {"kind": "playing", "key": key, "name": f["name"],
                                                     "network": f["network"], "text": f"{f['name']} is playing {f['game']}"})
            elif f["state"] in ("online", "ingame") and old["state"] in ("offline",):
                self.ctx.rpc.notify("social.toast", {"kind": "online", "key": key, "name": f["name"],
                                                     "network": f["network"], "text": f"{f['name']} is online"})

    # ---- events from networks --------------------------------------------------
    def incoming(self, network: str, fid: str, msg: dict, live: bool = False) -> None:
        key = f"{network}:{fid}"
        f = self._friends.get(key) or {"name": "A friend"}
        ts = float(msg.get("time") or time.time())
        msg = {**msg, "time": ts}
        self._record_recent(key, ts, str(msg.get("text") or ""))
        self.ctx.rpc.notify("social.message", {"key": key, "message": msg})
        if msg.get("mine"):
            self._save()
            self.ctx.rpc.notify("social.changed", self.overview())
            return
        if key == self._open:
            self._state["read"][key] = max(ts, time.time())
        else:
            self._state["unread"][key] = int(self._state["unread"].get(key, 0)) + 1
            if key in self._friends:
                self._friends[key]["unread"] = self._state["unread"][key]
            self.ctx.rpc.notify("social.toast", {"kind": "message", "key": key, "name": f["name"],
                                                 "network": network, "text": f"{f['name']}: {msg['text'][:120]}"})
        self._save()
        self.ctx.rpc.notify("social.changed", self.overview())

    def invited(self, network: str, fid: str, game: str) -> None:
        key = f"{network}:{fid}"
        f = self._friends.get(key) or {"name": "A friend"}
        self.ctx.rpc.notify("social.toast", {"kind": "invite", "key": key, "name": f["name"], "network": network,
                                             "text": f"{f['name']} invited you to play {game or 'a game'}"})

    # ---- RPC -------------------------------------------------------------------
    def overview(self) -> dict:
        # Playing, online, away, then offline (most recently seen first);
        # unread conversations first within each.
        friends = sorted(self._friends.values(), key=lambda f: (
            STATES.index(f["state"]), -f["unread"],
            -f["lastSeen"] if f["state"] == "offline" else 0, f["name"].casefold()))
        return {"networks": [n.status() for n in self.networks.values()], "friends": friends,
                "unread": sum(f["unread"] for f in friends), "ready": self._known}

    async def rpc_overview(self) -> dict:
        if self._task is None and not self._known:
            self._refresh_soon()
        return self.overview()

    async def rpc_watch(self, on: bool = True) -> None:
        """The social page is on screen (repeat every minute): check more often."""
        self._watched = time.monotonic() + 75 if on else 0.0
        if on:
            # On Desktop the first watch comes from Big Picture. An overview
            # may still be loading, so let that refresh finish first.
            if self._task is None:
                self.start()
            if not self._once or self._once.done():
                self._wake.set()

    def _target(self, key: str) -> tuple[Network, str, dict]:
        network, _, fid = key.partition(":")
        net = self.networks.get(network)
        if not net or not fid:
            raise RpcError("No such friend")
        return net, fid, self._friends.get(key, {})

    async def rpc_open(self, key: str) -> dict:
        """A conversation on screen: its messages, and live delivery while open."""
        net, fid, f = self._target(key)
        self._open = key
        self._state["unread"].pop(key, None)
        self._state["read"][key] = time.time()
        if key in self._friends:
            self._friends[key]["unread"] = 0
        self._save()
        messages = History()
        error = ""
        if net.chat:
            try:
                messages = await net.history(fid)
            except (ProviderError, RpcError) as err:
                error = str(err)
            if isinstance(net, SteamNetwork):
                try:
                    await net.open(fid)
                except (ProviderError, OSError) as err:
                    log.info("social: live chat unavailable: %s", err)
        sorted_msgs = sorted(messages, key=lambda m: m.get("time", 0))
        if sorted_msgs:
            last = sorted_msgs[-1]
            self._record_recent(key, float(last.get("time") or time.time()), str(last.get("text") or ""))
            self._save()
        self.ctx.rpc.notify("social.changed", self.overview())
        return {"friend": f, "messages": sorted_msgs, "error": error, "more": messages.more, "keeps": net.keeps}

    async def rpc_history(self, key: str, limit: int = 50) -> dict:
        """The newest messages of a conversation: asked again while it is open
        (so nothing is missed), and for more of them as the player scrolls
        back. more: there are older ones; keeps: how far back the service goes."""
        limit = max(1, min(1000, int(limit)))
        net, fid, _ = self._target(key)
        if not net.chat:
            return {"messages": [], "error": "", "more": False, "keeps": ""}
        try:
            found = await net.history(fid, limit)
            messages = sorted(found, key=lambda m: m.get("time", 0))
        except (ProviderError, RpcError) as err:
            return {"messages": [], "error": str(err), "more": False, "keeps": net.keeps}
        if messages:
            last = messages[-1]
            self._record_recent(key, float(last.get("time") or time.time()), str(last.get("text") or ""))
            self._save()
        return {"messages": messages, "error": "", "more": found.more, "keeps": net.keeps}

    async def rpc_close(self) -> None:
        self._open = ""
        steam = self.networks.get("steam")
        if isinstance(steam, SteamNetwork):
            await steam.close()

    async def rpc_send(self, key: str, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        net, fid, _ = self._target(key)
        try:
            await net.send(fid, text[:2000])
        except ProviderError as err:
            raise RpcError(str(err)) from err
        now = time.time()
        self._record_recent(key, now, text)
        self._save()
        # Always push immediately so the UI shows it live (FriendPage deduplicates any echo).
        self.ctx.rpc.notify("social.message", {"key": key, "message": {"mine": True, "text": text, "time": now}})
        self.ctx.rpc.notify("social.changed", self.overview())

    async def rpc_invite(self, key: str) -> None:
        """Invite a friend into the game that is running now."""
        net, fid, _ = self._target(key)
        current = self.ctx.launcher.current
        if not current:
            raise RpcError("Start a game first, then invite friends into it.")
        game = self.ctx.library.game(current["gameId"])
        try:
            await net.invite(fid, game)
        except ProviderError as err:
            raise RpcError(str(err)) from err

    async def rpc_join(self, key: str) -> dict:
        """Start the game a friend is playing (theirs to join from inside it)."""
        _, _, f = self._target(key)
        if not f.get("gameId"):
            raise RpcError(f"{f.get('game') or 'That game'} is not in your library.")
        if not f.get("installed"):
            raise RpcError(f"Install {f['game']} first.")
        return await self.ctx.library.rpc_launch(f["gameId"])

    async def rpc_signIn(self, network: str) -> dict:
        if network == "fluxer" and (net := self.networks.get(network)):
            return await net.sign_in()
        if network == "discord" and "discord" in self.networks:
            return await self.networks["discord"].bridge.sign_in()  # type: ignore[attr-defined]
        raise RpcError("Sign in to that store in Accounts")

    async def rpc_cancelSignIn(self, network: str) -> None:
        if network == "fluxer" and (net := self.networks.get(network)):
            await net.cancel_sign_in()

    async def rpc_signOut(self, network: str) -> None:
        if network == "discord" and "discord" in self.networks:
            await self.networks["discord"].bridge.sign_out()  # type: ignore[attr-defined]
            self._wake.set()
        elif network == "fluxer" and (net := self.networks.get(network)):
            await net.sign_out()
            self._wake.set()

    async def forget_network(self, network: str) -> None:
        async with self._lock:
            prefix = network + ":"
            for category in ("read", "unread", "recent"):
                self._state[category] = {key: value for key, value in self._state[category].items() if not key.startswith(prefix)}
            self._friends = {key: f for key, f in self._friends.items() if f["network"] != network}
            self._save()
        self.ctx.rpc.notify("social.changed", self.overview())

    def changed(self) -> None:
        """Something signed in or out: check again now."""
        self._wake.set()
        if self._task is None:
            self._refresh_soon()

    def _refresh_soon(self) -> None:
        """One refresh (and its social.changed) without the poll loop; a
        change while one runs asks for another after it."""
        if self._once and not self._once.done():
            self._once_again = True
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._once = loop.create_task(self._refresh_once())

    async def _refresh_once(self) -> None:
        while True:
            self._once_again = False
            try:
                await self.refresh()
            except Exception:
                log.exception("social: refresh failed")
            if not self._once_again:
                return

"""Save backups to the player's home server, for games no store's cloud keeps.

Ludusavi knows where some 20,000 PC games keep their saves (PCGamingWiki's
manifest): it backs a game's saves up into a local folder and restores them,
and with rclone mirrors that folder to a server. Here the server is the
player's own machine at home, reached over SFTP with the console's own SSH
key; the player's password is typed once, to add that key, and not kept.

Everything lives in ~/.config/mudos/home-saves (0700): the key, the server's
host key as first seen, rclone's remote "home" and Ludusavi's configuration.
The local backups are in Games/saves/home.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
import shutil
import socket
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from . import cloud_login, procutil
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.homesaves")

LUDUSAVI = "/usr/lib/mudos/bin/ludusavi"
RCLONE = shutil.which("rclone") or "/usr/bin/rclone"
SSH_OPTIONS = ["-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=10"]
ASKPASS = '#!/bin/sh\nprintf "%s\\n" "$MUDOS_SSH_SECRET"\n'


def check_host(host: str) -> tuple[str, int]:
    """"margaret", "192.168.0.197" or "nas.local:2222" -> (host, port)."""
    host = host.strip()
    port = 22
    match = re.fullmatch(r"(.+):(\d{1,5})", host)
    if match and ":" not in match.group(1):
        host, port = match.group(1), int(match.group(2))
    if not re.fullmatch(r"[A-Za-z0-9._-]+|\[[0-9A-Fa-f:]+\]|[0-9A-Fa-f:]+", host) or host.startswith("-"):
        raise RpcError("Enter the server's name or address, like 192.168.0.10.")
    return host.strip("[]"), port


def check_folder(folder: str) -> str:
    folder = folder.strip().strip("/") if not folder.strip().startswith("/") else folder.strip().rstrip("/")
    if not folder or not re.fullmatch(r"[A-Za-z0-9._/ -]+", folder) or ".." in folder.split("/"):
        raise RpcError("The folder can have letters, numbers, spaces, dots, dashes and slashes.")
    return folder


DEFAULT_CLIENTS: dict[str, dict[str, str]] = {
    "drive": {
        "clientId": "644419529740-1qfdq3d9kmtb3a8glpkd9bv9tnsffkvg.apps.googleusercontent.com",
        "clientSecret": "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",
    },
    "dropbox": {
        "clientId": "u374era79gjyo60",
    },
}


class HomeSaves:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.dir = ctx.paths.config / "home-saves"
        self.key = self.dir / "id_ed25519"
        self.known_hosts = self.dir / "known_hosts"
        self._lock = asyncio.Lock()
        self._login = None
        self._select(self.settings().get("target", ""))

    def _select(self, target):
        if not isinstance(target, str) or not re.fullmatch("cloud-[0-9a-f]{24}", target):
            target = ""
        self.target = target
        base = self.dir / target
        self.rclone_conf = base / "rclone.conf"
        self.config = base / "ludusavi"
        self.local = self.ctx.paths.games / "saves" / (target or "home")

    # ---- what is set up ---------------------------------------------------------------
    def settings(self) -> dict:
        try:
            return json.loads((self.dir / "settings.json").read_text())
        except (OSError, ValueError):
            return {}

    def _ludusavi_bin(self) -> str:
        for cand in (self.ctx.paths.libexec / "bin" / "ludusavi", Path(LUDUSAVI)):
            if cand.exists():
                return str(cand)
        return shutil.which("ludusavi") or LUDUSAVI

    def _rclone_bin(self) -> str:
        return shutil.which("rclone") or RCLONE

    @property
    def on(self) -> bool:
        s = self.settings()
        return bool((s.get("host") or s.get("cloud")) and s.get("on")) and Path(self._ludusavi_bin()).exists()

    def status(self) -> dict:
        s = self.settings()
        return {"on": self.on, "cloud": cloud_login.NAMES.get(s.get("cloud"), ""),
                "services": [{"id": k, "name": cloud_login.NAMES[k]} for k in self.clients()],
                "host": s.get("host", ""), "port": s.get("port", 22), "user": s.get("user", ""),
                "folder": s.get("folder", "mudos-saves"), "hostKey": s.get("hostKey", ""),
                "available": Path(self._ludusavi_bin()).exists() and Path(self._rclone_bin()).exists(),
                "publicKey": self.key.with_suffix(".pub").read_text().strip() if self.key.with_suffix(".pub").exists() else ""}

    # ---- setting up -------------------------------------------------------------------
    async def set_up(self, host: str, user: str, password: str, folder: str) -> dict:
        host, port = check_host(host)
        user = user.strip()
        if not re.fullmatch(r"[a-z_][a-z0-9_.-]*\$?", user, re.IGNORECASE):
            raise RpcError("Enter your user name on the server.")
        folder = check_folder(folder or "mudos-saves")
        if not self.status()["available"]:
            raise RpcError("Ludusavi or rclone is missing: reinstall the console's software.")
        async with self._lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            self.dir.chmod(0o700)
            if not self.key.exists():
                await procutil.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C",
                                    f"mudos@{socket.gethostname()}", "-f", str(self.key)], timeout=30)
            # The server as first met: remembered, and any other later refused.
            try:
                scan = await procutil.run(["ssh-keyscan", "-T", "8", "-p", str(port), "-t", "ed25519,ecdsa,rsa", host],
                                          timeout=20)
            except procutil.CommandError:
                scan = ""
            if not scan.strip():
                raise RpcError(f"Nothing answered at {host}. Check the address and that the server is on.")
            self.known_hosts.write_text(scan)
            fingerprint = (await procutil.run(["ssh-keygen", "-l", "-f", str(self.known_hosts)], timeout=10)).split()
            fingerprint = fingerprint[1] if len(fingerprint) > 1 else ""
            target = [*SSH_OPTIONS, "-o", f"UserKnownHostsFile={self.known_hosts}", "-o", "StrictHostKeyChecking=yes",
                      "-p", str(port), f"{user}@{host}"]
            if password:
                await self._add_key(target, password)
            # From here on the key alone; and the folder made.
            try:
                await procutil.run(["ssh", "-i", str(self.key), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", *target,
                                    "sh -c " + shlex.quote(f'mkdir -p "{self._remote_folder(folder)}"')], timeout=40)
            except procutil.CommandError as err:
                log.info("home server: %s", err)
                if "Permission denied" in str(err):
                    raise RpcError("The server did not accept the console's key. Check the password, or add the "
                                   "key shown here to ~/.ssh/authorized_keys on the server.") from None
                raise RpcError(f"Could not reach {host}: {str(err)[-160:]}") from None
            # The local backups are what was last synced with the server: for
            # another server (or folder) they mean nothing, so they go aside
            # and the first sync with it starts as on a new console.
            before = self.settings()
            self._select("")
            changed = (before.get("host"), before.get("port", 22), before.get("user"), before.get("folder")) != (
                host, port, user, folder)
            if before and changed and self.local.is_dir() and any(self.local.iterdir()):
                self.local.rename(self.local.with_name(f"home-{time.time_ns()}"))
            self._write_config(host, port, user, folder)
            settings = {"on": True, "host": host, "port": port, "user": user, "folder": folder, "hostKey": fingerprint}
            (self.dir / "settings.json").write_text(json.dumps(settings))
        asyncio.create_task(self._refresh_manifest())
        return self.status()

    # ---- a key for another console (the seed, B12) ---------------------------------
    async def mint_console_key(self) -> dict:
        """A new key for a console being seeded (Mudos Desktop's USB stick):
        added to the server with this machine's own working access, marked
        restrict and mudos-console so it can be found and removed. Each
        console its own key, never this machine's. {key, publicKey, knownHosts}."""
        s = self.settings()
        if not (s.get("on") and s.get("host") and self.key.exists() and self.known_hosts.exists()):
            raise RpcError("Home Saves is not set up here.")
        stamp = time.strftime("%Y-%m-%d")
        with tempfile.TemporaryDirectory(prefix="mudos-console-key-") as tmp:
            key = Path(tmp) / "id_ed25519"
            await procutil.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"mudos-console {stamp}",
                                "-f", str(key)], timeout=30)
            private, public = key.read_text(), key.with_suffix(".pub").read_text().strip()
        body = public.split()[1]
        script = ('umask 077; mkdir -p "$HOME/.ssh" && touch "$HOME/.ssh/authorized_keys" && '
                  f'{{ grep -qF "{body}" "$HOME/.ssh/authorized_keys" || '
                  f'printf "%s\\n" "restrict {public}" >> "$HOME/.ssh/authorized_keys"; }}')
        target = [*SSH_OPTIONS, "-o", f"UserKnownHostsFile={self.known_hosts}", "-o", "StrictHostKeyChecking=yes",
                  "-p", str(s.get("port") or 22), f"{s['user']}@{s['host']}"]
        try:
            await procutil.run(["ssh", "-i", str(self.key), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", *target,
                                "sh -c " + shlex.quote(script)], timeout=40)
        except procutil.CommandError as err:
            raise RpcError(f"Could not add the console's key to {s['host']}: {str(err)[-160:]}") from None
        return {"key": private, "publicKey": public, "knownHosts": self.known_hosts.read_text()}

    def install_key(self, private: str, public: str, known_hosts: str) -> None:
        """A key the seed brought: this console's from now on."""
        self.dir.mkdir(parents=True, exist_ok=True)
        self.dir.chmod(0o700)
        for path, text, mode in ((self.key, private, 0o600), (self.key.with_suffix(".pub"), public + "\n", 0o644),
                                 (self.known_hosts, known_hosts, 0o644)):
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(text if text.endswith("\n") else text + "\n")
            tmp.chmod(mode)
            tmp.replace(path)

    async def finish_from_seed(self, attempts: int = 40, wait: float = 30) -> bool:
        """Turn Home Saves on with the seeded key once the server answers
        (first boot may be before the network): the normal set-up, without
        a password. Left unfinished (the console then asks once) if it never does."""
        for _ in range(attempts):
            s = self.settings()
            if s.get("on") or not s.get("host"):
                return bool(s.get("on"))
            host = f"{s['host']}:{s['port']}" if int(s.get("port") or 22) != 22 else s["host"]
            try:
                await self.set_up(host, s.get("user", ""), "", s.get("folder") or "mudos-saves")
                log.info("home saves: set up with the seeded key")
                return True
            except RpcError as err:
                log.info("home saves from the seed: not yet (%s)", err)
            await asyncio.sleep(wait)
        return False

    async def _refresh_manifest(self) -> None:
        try:
            await self.ludusavi("manifest", "update", timeout=300)
        except procutil.CommandError as err:
            log.warning("ludusavi manifest: %s", err)

    def _remote_folder(self, folder: str) -> str:
        return folder if folder.startswith("/") else "$HOME/" + folder

    async def _add_key(self, target: list[str], password: str) -> None:
        """The console's key into the server's authorized_keys, signed in this
        once with the player's password (given to ssh by an askpass helper,
        from the environment; never written down)."""
        askpass = self.dir / "askpass"
        askpass.write_text(ASKPASS)
        askpass.chmod(0o700)
        public = self.key.with_suffix(".pub").read_text().strip()
        body = public.split()[1]
        script = ('umask 077; mkdir -p "$HOME/.ssh" && touch "$HOME/.ssh/authorized_keys" && '
                  f'{{ grep -qF "{body}" "$HOME/.ssh/authorized_keys" || '
                  f'printf "%s\\n" "restrict {public}" >> "$HOME/.ssh/authorized_keys"; }}')
        env = {"SSH_ASKPASS": str(askpass), "SSH_ASKPASS_REQUIRE": "force", "DISPLAY": os.environ.get("DISPLAY", ":0"),
               "MUDOS_SSH_SECRET": password}
        try:
            await procutil.run(["setsid", "-w", "ssh", "-o", "PubkeyAuthentication=no", "-o", "NumberOfPasswordPrompts=1",
                                "-o", "PreferredAuthentications=password,keyboard-interactive", *target,
                                "sh -c " + shlex.quote(script)], env=env, timeout=40)
        except procutil.CommandError as err:
            if "Permission denied" in str(err):
                raise RpcError("The server did not accept that user name and password.") from None
            raise RpcError(f"Could not sign in to the server: {str(err)[-160:]}") from None

    def _write_config(self, host: str, port: int, user: str, folder: str) -> None:
        self.rclone_conf.write_text(
            "[home]\ntype = sftp\n"
            f"host = {host}\nuser = {user}\nport = {port}\n"
            f"key_file = {self.key}\nknown_hosts_file = {self.known_hosts}\n"
            # No shell commands on the server (its login shell may be anything):
            # files compare by size and time.
            "shell_type = none\n")
        self.rclone_conf.chmod(0o600)
        self._write_ludusavi(folder)

    def _write_ludusavi(self, folder):
        self.config.mkdir(parents=True, exist_ok=True)
        self.local.mkdir(parents=True, exist_ok=True)
        q = json.dumps   # YAML reads JSON strings
        (self.config / "config.yaml").write_text(
            f"backup:\n  path: {q(str(self.local))}\n"
            f"restore:\n  path: {q(str(self.local))}\n"
            "cloud:\n  remote:\n    Custom:\n      id: home\n"
            f"  path: {q(folder)}\n  synchronize: false\n"
            f"apps:\n  rclone:\n    path: {q(self._rclone_bin())}\n"
            f"    arguments: {q('--config ' + str(self.rclone_conf) + ' --user-agent mudos --fast-list --ignore-checksum --contimeout 15s')}\n")

    def clients(self):
        clients = {k: dict(v) for k, v in DEFAULT_CLIENTS.items()}
        try:
            data = json.loads((self.dir / "clients.json").read_text())
        except (OSError, ValueError):
            return clients
        if not isinstance(data, dict):
            return clients
        for service in ("drive", "dropbox"):
            if service not in data:
                continue
            client = data.get(service)
            if client is None or client is False:
                clients.pop(service, None)
                continue
            if not isinstance(client, dict) or not client.get("clientId"):
                continue
            if service == "drive" and not client.get("clientSecret"):
                continue
            clients[service] = client
        return clients

    async def start_cloud(self, kind, address, user, password):
        client = self.clients().get(kind)
        if client is None or not self.status()["available"]:
            raise RpcError("That service is not configured.")
        login = cloud_login.Login(kind, client, self._rclone_bin())
        self._login = login
        try:
            return await login.start(address, user, password)
        except Exception:  # noqa: BLE001
            if self._login is login:
                self._login = None
            raise RpcError("Could not start sign-in. Check the service and its address.") from None

    async def poll_cloud(self, code):
        async with self._lock:
            login = self._login
            if not login:
                raise RpcError("Start sign-in again.")
            pending = False
            try:
                fields = await login.poll(code)
                if fields is None:
                    pending = True
                    return False
                await self._activate_cloud(login, fields)
            except RpcError as err:
                log.warning("cloud home saves sign-in failed (%s): %s", login.kind, err)
                raise
            except Exception as err:  # noqa: BLE001
                log.warning("cloud home saves sign-in failed (%s): %s", login.kind, type(err).__name__)
                raise RpcError("Could not connect. Your previous destination is unchanged.") from None
            finally:
                if self._login is login and not pending:
                    self._login = None
        asyncio.create_task(self._refresh_manifest())
        return True

    async def _activate_cloud(self, login, fields):
        # Probe a separate remote. A refusal or B must leave the old key,
        # sync baseline, destination and backups together.
        target = "cloud-" + os.urandom(12).hex()
        folder = "mudos-saves"
        base = self.dir / target
        base.mkdir(mode=0o700, parents=True)
        old = self.settings().get("target", "")
        try:
            conf = base / "rclone.conf"
            conf.touch(mode=0o600)
            conf.write_text("[home]\n" + "".join(f"{k} = {cloud_login.field(v)}\n" for k, v in fields.items()))
            await procutil.run([self._rclone_bin(), "--config", str(conf), "--user-agent", "mudos",
                                "--retries", "1", "mkdir", "home:" + folder], timeout=30)
            if self._login is not login:
                raise RpcError("Sign-in cancelled.")
            self._select(target)
            self._write_ludusavi(folder)
            tmp = base / "settings.tmp"
            tmp.write_text(json.dumps({"on": True, "folder": folder, "cloud": login.kind, "target": target}))
            tmp.replace(self.dir / "settings.json")
        except BaseException:
            self._select(old)
            shutil.rmtree(base, ignore_errors=True)
            raise

    def cancel_login(self):
        self._login = None

    def turn_off(self) -> dict:
        self.cancel_login()
        s = self.settings()
        if s:
            s["on"] = False
            (self.dir / "settings.json").write_text(json.dumps(s))
        return self.status()

    # ---- Ludusavi ----------------------------------------------------------------------
    async def ludusavi(self, *args: str, timeout: float = 300) -> str:
        return await procutil.run([self._ludusavi_bin(), "--config", str(self.config), "--try-manifest-update", *args],
                                  timeout=timeout)

    async def api(self, *args: str, timeout: float = 300) -> dict:
        """Ludusavi's JSON answer, which it gives even when something failed
        (a game it does not know): stdout whatever the exit code."""
        bin_path = self._ludusavi_bin()
        proc = await asyncio.create_subprocess_exec(
            bin_path, "--config", str(self.config), "--try-manifest-update", *args, "--api",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise procutil.CommandError([bin_path, *args], -1, "timed out") from None
        def json_in(data: bytes) -> str:
            text = data.decode(errors="replace")
            # Cloud commands may draw a progress line (terminal codes) first.
            return text[text.find("{"):].strip() if "{" in text else ""
        # Ludusavi 0.31's cloud commands answer on stderr, the rest on stdout.
        text = json_in(out) or json_in(err)
        if not text and proc.returncode == 0:
            return {}
        if not text:
            raise procutil.CommandError([LUDUSAVI, *args], proc.returncode, err.decode(errors="replace"))
        if out.strip() and err.strip():
            log.info("ludusavi %s: %s", args[0], err.decode(errors="replace").strip()[-300:])
        return json.loads(text)

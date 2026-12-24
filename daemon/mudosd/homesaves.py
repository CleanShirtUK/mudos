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
import contextlib
import json
import logging
import os
import re
import shlex
import shutil
import signal
import socket
import tempfile
import time
from datetime import UTC, datetime, timedelta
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
}


class MigrationPullError(Exception):
    def __init__(self, source_name: str, detail: str = "") -> None:
        self.source_name = source_name
        self.detail = detail
        super().__init__(f"Could not pull saves from {source_name}: {detail}" if detail
                         else f"Could not pull saves from {source_name}")


class HomeSaves:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.dir = ctx.paths.config / "home-saves"
        self.key = self.dir / "id_ed25519"
        self.known_hosts = self.dir / "known_hosts"
        self._lock = asyncio.Lock()
        # Ludusavi processes that may write its files (the manifest, its
        # cache) run alone; see checks().
        self._ludusavi_lock = asyncio.Lock()
        self._login = None
        self._pending_cloud_switch: dict | None = None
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
            data = json.loads((self.dir / "settings.json").read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_settings(self, settings: dict) -> None:
        """Whole or not at all: a power cut must not turn Home Saves off."""
        tmp = self.dir / "settings.json.tmp"
        with open(tmp, "w") as out:
            out.write(json.dumps(settings))
            out.flush()
            os.fsync(out.fileno())
        tmp.replace(self.dir / "settings.json")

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

    # ---- destination switching / migration --------------------------------------------
    def _destination_name(self, s: dict) -> str:
        if s.get("cloud"):
            return cloud_login.NAMES.get(s["cloud"], str(s["cloud"]))
        if s.get("host"):
            return str(s["host"])
        return ""

    def _previous_destination(self) -> dict | None:
        s = self.settings()
        name = self._destination_name(s)
        if not name or not self.rclone_conf.is_file():
            return None
        return {
            "name": name,
            "settings": s,
            "target": self.target,
            "conf": self.rclone_conf,
            "folder": str(s.get("folder") or "mudos-saves"),
            "local": self.local,
            "profiles": self.config.parent / "profiles",
        }

    def _emit_migration(self, stage: str, message: str = "") -> None:
        rpc = getattr(self.ctx, "rpc", None)
        if rpc is not None:
            rpc.notify("saves.homeMigration", {"stage": stage, "message": message})

    def _copy_tree(self, src: Path, dst: Path, *, exclude_top: set[str] | None = None) -> int:
        if not src.is_dir():
            return 0
        count = 0
        for root, dirs, files in os.walk(src):
            rel_root = Path(root).relative_to(src)
            if rel_root == Path(".") and exclude_top:
                dirs[:] = [d for d in dirs if d not in exclude_top]
            target_dir = dst / rel_root
            target_dir.mkdir(parents=True, exist_ok=True)
            for fname in files:
                src_file = Path(root) / fname
                dst_file = target_dir / fname
                if not src_file.is_file() or src_file.is_symlink():
                    continue
                shutil.copy2(src_file, dst_file)
                count += 1
        return count

    async def _migrate_between(
        self,
        prev: dict,
        new_conf: Path,
        new_folder: str,
        new_name: str,
        new_local: Path,
        new_profiles: Path,
        *,
        pull_remote: bool = True,
    ) -> dict:
        """Pull from the previous destination into a private staging directory,
        then push to the new destination (--update, never deleting remote files),
        and seed the new local cache and profile baselines."""
        self.dir.mkdir(parents=True, exist_ok=True)
        rclone = self._rclone_bin()
        old_name = prev["name"]
        source_kind = "remote" if pull_remote else "local"
        try:
            with tempfile.TemporaryDirectory(dir=self.dir, prefix=".migrate-") as tmp:
                stage = Path(tmp)
                if pull_remote:
                    self._emit_migration("pull", f"Pulling saves from {old_name}…")
                    try:
                        await procutil.run(
                            [rclone, "--config", str(prev["conf"]), "--user-agent", "mudos",
                             "--retries", "2", "--low-level-retries", "2",
                             "copy", f"home:{prev['folder']}", str(stage)],
                            timeout=600,
                        )
                    except procutil.CommandError as err:
                        if err.code not in (3, 4):  # directory/file missing on old remote
                            raise MigrationPullError(old_name, str(err)[-200:]) from err
                    except OSError as err:
                        raise MigrationPullError(old_name, str(err)) from err
                else:
                    self._emit_migration("pull", "Preparing local save backups…")
                    await asyncio.to_thread(self._copy_tree, prev["local"], stage)
                    if prev["profiles"].is_dir():
                        await asyncio.to_thread(self._copy_tree, prev["profiles"], stage / "profiles")

                file_count = sum(1 for p in stage.rglob("*") if p.is_file())
                if file_count > 0:
                    self._emit_migration("push", f"Uploading saves to {new_name}…")
                    try:
                        await procutil.run(
                            [rclone, "--config", str(new_conf), "--user-agent", "mudos",
                             "--retries", "2", "--low-level-retries", "2",
                             "copy", "--update", str(stage), f"home:{new_folder}"],
                            timeout=600,
                        )
                    except (procutil.CommandError, OSError) as err:
                        log.warning("home saves migration upload failed (%s -> %s): %s", old_name, new_name, err)
                        raise RpcError(
                            f"Could not upload saves to {new_name}. Your previous destination is unchanged."
                        ) from None
                    new_local.mkdir(parents=True, exist_ok=True)
                    await asyncio.to_thread(
                        self._copy_tree, stage, new_local, exclude_top={"profiles", "profile-history"}
                    )
                    if (stage / "profiles").is_dir():
                        new_profiles.mkdir(parents=True, exist_ok=True)
                        await asyncio.to_thread(self._copy_tree, stage / "profiles", new_profiles)
            return {"migrated": True, "from": old_name, "source": source_kind, "files": file_count}
        finally:
            self._emit_migration("done", "")

    def _clear_pending_cloud_switch(self) -> None:
        pending = self._pending_cloud_switch
        self._pending_cloud_switch = None
        if pending:
            base = pending.get("base")
            if isinstance(base, Path):
                shutil.rmtree(base, ignore_errors=True)

    # ---- setting up -------------------------------------------------------------------
    async def set_up(
        self,
        host: str,
        user: str,
        password: str,
        folder: str,
        *,
        skip_pull: bool = False,
        allow_switch_confirm: bool = False,
    ) -> dict:
        host, port = check_host(host)
        user = user.strip()
        if not re.fullmatch(r"[a-z_][a-z0-9_.-]*\$?", user, re.IGNORECASE):
            raise RpcError("Enter your user name on the server.")
        folder = check_folder(folder or "mudos-saves")
        if not self.status()["available"]:
            raise RpcError("Ludusavi or rclone is missing: reinstall the console's software.")
        migration: dict | None = None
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

            # Stage known_hosts and rclone.conf so a previous SSH server's config
            # remains intact while we verify the new server and migrate saves.
            staged_hosts = self.dir / ".known_hosts.new"
            staged_hosts.write_text(scan)
            staged_hosts.chmod(0o644)
            staged_rclone = self.dir / ".rclone.conf.new"
            try:
                fingerprint = (await procutil.run(["ssh-keygen", "-l", "-f", str(staged_hosts)], timeout=10)).split()
                fingerprint = fingerprint[1] if len(fingerprint) > 1 else ""
                target = [*SSH_OPTIONS, "-o", f"UserKnownHostsFile={staged_hosts}", "-o", "StrictHostKeyChecking=yes",
                          "-p", str(port), f"{user}@{host}"]
                if password:
                    await self._add_key(target, password)
                # From here on the key alone; and the folder made.
                try:
                    await procutil.run(["ssh", "-i", str(self.key), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                                        *target, "sh -c " + shlex.quote(f'mkdir -p "{self._remote_folder(folder)}"')],
                                       timeout=40)
                except procutil.CommandError as err:
                    log.info("home server: %s", err)
                    if "Permission denied" in str(err):
                        raise RpcError("The server did not accept the console's key. Check the password, or add the "
                                       "key shown here to ~/.ssh/authorized_keys on the server.") from None
                    raise RpcError(f"Could not reach {host}: {str(err)[-160:]}") from None

                before = self.settings()
                same_ssh = (
                    not before.get("cloud")
                    and (before.get("host"), before.get("port", 22), before.get("user"), before.get("folder"))
                    == (host, port, user, folder)
                )
                prev = None if same_ssh else self._previous_destination()
                new_local = self.ctx.paths.games / "saves" / "home"
                new_profiles = self.dir / "profiles"

                if prev is not None:
                    self._write_rclone_sftp(staged_rclone, host, port, user, staged_hosts)
                    staged_local = new_local.with_name(f".home-migrate-{time.time_ns()}")
                    staged_profiles = self.dir / f".profiles-migrate-{time.time_ns()}"
                    try:
                        migration = await self._migrate_between(
                            prev, staged_rclone, folder, host, staged_local, staged_profiles,
                            pull_remote=not skip_pull,
                        )
                    except MigrationPullError as err:
                        shutil.rmtree(staged_local, ignore_errors=True)
                        shutil.rmtree(staged_profiles, ignore_errors=True)
                        if allow_switch_confirm:
                            return {
                                "needsConfirm": True,
                                "oldName": err.source_name,
                                "message": (
                                    f"Could not reach {err.source_name} to pull your saves. "
                                    f"Switch to {host} anyway using this console's local backups?"
                                ),
                            }
                        raise RpcError(
                            f"Could not pull saves from {err.source_name}. Your previous destination is unchanged."
                        ) from None
                    except BaseException:
                        shutil.rmtree(staged_local, ignore_errors=True)
                        shutil.rmtree(staged_profiles, ignore_errors=True)
                        raise

                    self._select("")
                    if new_local.is_dir() and any(new_local.iterdir()):
                        new_local.rename(new_local.with_name(f"home-{time.time_ns()}"))
                    if staged_local.is_dir():
                        if new_local.exists():
                            shutil.rmtree(new_local, ignore_errors=True)
                        staged_local.rename(new_local)
                    if staged_profiles.is_dir():
                        new_profiles.mkdir(parents=True, exist_ok=True)
                        self._copy_tree(staged_profiles, new_profiles)
                        shutil.rmtree(staged_profiles, ignore_errors=True)
                else:
                    self._select("")
                    changed = (before.get("host"), before.get("port", 22), before.get("user"), before.get("folder")) != (
                        host, port, user, folder)
                    if before and changed and self.local.is_dir() and any(self.local.iterdir()):
                        self.local.rename(self.local.with_name(f"home-{time.time_ns()}"))

                self._clear_pending_cloud_switch()
                staged_hosts.replace(self.known_hosts)
                self._write_config(host, port, user, folder)
                settings = {"on": True, "host": host, "port": port, "user": user, "folder": folder, "hostKey": fingerprint}
                self._save_settings(settings)
            finally:
                staged_hosts.unlink(missing_ok=True)
                staged_rclone.unlink(missing_ok=True)
        asyncio.create_task(self._refresh_manifest())
        result = self.status()
        if migration:
            result["migration"] = migration
        return result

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

    def _write_rclone_sftp(self, path: Path, host: str, port: int, user: str, known_hosts: Path) -> None:
        path.write_text(
            "[home]\ntype = sftp\n"
            f"host = {host}\nuser = {user}\nport = {port}\n"
            f"key_file = {self.key}\nknown_hosts_file = {known_hosts}\n"
            # No shell commands on the server (its login shell may be anything):
            # files compare by size and time.
            "shell_type = none\n")
        path.chmod(0o600)

    def _write_config(self, host: str, port: int, user: str, folder: str) -> None:
        self._write_rclone_sftp(self.rclone_conf, host, port, user, self.known_hosts)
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
        self._clear_pending_cloud_switch()
        login = cloud_login.Login(kind, client, self._rclone_bin())
        self._login = login
        try:
            return await login.start(address, user, password)
        except Exception:  # noqa: BLE001
            if self._login is login:
                self._login = None
            raise RpcError("Could not start sign-in. Check the service and its address.") from None

    async def poll_cloud(self, code="", *, skip_pull: bool = False) -> dict:
        migration: dict | None = None
        async with self._lock:
            if skip_pull and self._pending_cloud_switch is not None:
                staged = self._pending_cloud_switch
                self._pending_cloud_switch = None
                try:
                    migration = await self._finish_cloud_activation(
                        staged["login"], staged["target"], staged["base"], staged["conf"], staged["folder"],
                        skip_pull=True, keep_on_pull_error=False,
                    )
                except RpcError as err:
                    log.warning("cloud home saves fallback switch failed (%s): %s", staged["login"].kind, err)
                    raise
                except Exception as err:  # noqa: BLE001
                    log.warning("cloud home saves fallback switch failed (%s): %s",
                                staged["login"].kind, type(err).__name__)
                    raise RpcError("Could not connect. Your previous destination is unchanged.") from None
                finally:
                    if self._login is staged["login"]:
                        self._login = None
            else:
                login = self._login
                if not login:
                    raise RpcError("Start sign-in again.")
                pending = False
                try:
                    fields = await login.poll(code)
                    if fields is None:
                        pending = True
                        return {"ready": False}
                    migration = await self._activate_cloud(
                        login, fields, skip_pull=skip_pull, keep_on_pull_error=True,
                    )
                except MigrationPullError as err:
                    pending = True
                    new_name = cloud_login.NAMES.get(login.kind, login.kind)
                    return {
                        "ready": False,
                        "needsConfirm": True,
                        "oldName": err.source_name,
                        "message": (
                            f"Could not reach {err.source_name} to pull your saves. "
                            f"Switch to {new_name} anyway using this console's local backups?"
                        ),
                    }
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
        result: dict = {"ready": True}
        if migration:
            result["migration"] = migration
        return result

    async def _activate_cloud(
        self,
        login,
        fields,
        *,
        skip_pull: bool = False,
        keep_on_pull_error: bool = False,
    ) -> dict | None:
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
        except BaseException:
            self._select(old)
            shutil.rmtree(base, ignore_errors=True)
            raise
        return await self._finish_cloud_activation(
            login, target, base, conf, folder,
            skip_pull=skip_pull, keep_on_pull_error=keep_on_pull_error,
        )

    async def _finish_cloud_activation(
        self,
        login,
        target: str,
        base: Path,
        conf: Path,
        folder: str,
        *,
        skip_pull: bool = False,
        keep_on_pull_error: bool = False,
    ) -> dict | None:
        old = self.settings().get("target", "")
        prev = self._previous_destination()
        new_local = self.ctx.paths.games / "saves" / target
        new_profiles = base / "profiles"
        new_name = cloud_login.NAMES.get(login.kind, login.kind)
        migration: dict | None = None
        try:
            if prev is not None:
                migration = await self._migrate_between(
                    prev, conf, folder, new_name, new_local, new_profiles,
                    pull_remote=not skip_pull,
                )
            if self._login is not login:
                raise RpcError("Sign-in cancelled.")
            self._select(target)
            self._write_ludusavi(folder)
            tmp = base / "settings.tmp"
            tmp.write_text(json.dumps({"on": True, "folder": folder, "cloud": login.kind, "target": target}))
            tmp.replace(self.dir / "settings.json")
            return migration
        except MigrationPullError:
            self._select(old)
            shutil.rmtree(new_local, ignore_errors=True)
            shutil.rmtree(new_profiles, ignore_errors=True)
            if keep_on_pull_error:
                self._pending_cloud_switch = {
                    "login": login, "target": target, "base": base, "conf": conf, "folder": folder,
                }
            else:
                shutil.rmtree(base, ignore_errors=True)
            raise
        except BaseException:
            self._select(old)
            shutil.rmtree(new_local, ignore_errors=True)
            shutil.rmtree(base, ignore_errors=True)
            raise

    def cancel_login(self):
        self._login = None
        self._clear_pending_cloud_switch()

    def turn_off(self) -> dict:
        self.cancel_login()
        s = self.settings()
        if s:
            s["on"] = False
            self._save_settings(s)
        return self.status()

    # ---- Ludusavi ----------------------------------------------------------------------
    async def ludusavi(self, *args: str, timeout: float = 300) -> str:
        async with self._ludusavi_lock:
            return await self._update_or_run(*args, timeout=timeout)

    async def _update_or_run(self, *args: str, timeout: float) -> str:
        return await procutil.run([self._ludusavi_bin(), "--config", str(self.config), "--try-manifest-update", *args],
                                  timeout=timeout)

    async def api(self, *args: str, timeout: float = 300) -> dict:
        """Ludusavi's JSON answer, which it gives even when something failed
        (a game it does not know): stdout whatever the exit code."""
        async with self._ludusavi_lock:
            return await self._api("--try-manifest-update", *args, timeout=timeout)

    async def checks(self, *commands: tuple[str, ...], timeout: float = 300) -> list[dict]:
        """Several previews at once (each takes 1.5 to 2 s on a Steam Deck,
        most of it reading the manifest). None of them may update the
        manifest: when that is due it is done first, by itself, so no process
        writes it while another writes or reads it."""
        async with self._ludusavi_lock:
            if self._manifest_due():
                try:
                    await self._update_or_run("manifest", "update", timeout=timeout)
                except procutil.CommandError as err:
                    log.warning("ludusavi manifest: %s", err)      # offline: the one here will do
            answers = await asyncio.gather(
                *(self._api("--no-manifest-update", *c, timeout=timeout) for c in commands), return_exceptions=True)
        for answer in answers:
            if isinstance(answer, BaseException):
                raise answer
        return answers

    def _manifest_due(self) -> bool:
        """Whether Ludusavi would look for a newer manifest (a day after it
        last did), has none, or is a new version that will rewrite its files."""
        cache = self.config / "cache.yaml"
        try:
            if not (self.config / "manifest.yaml").is_file():
                return True
            if Path(self._ludusavi_bin()).stat().st_mtime > cache.stat().st_mtime:
                return True
            manifests = cache.read_text().split("\nmanifests:", 1)[1]
            checked = re.search(r'checked: "(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)', manifests)
            then = datetime.fromisoformat(checked[1] + "+00:00")
        except (OSError, ValueError, IndexError, TypeError):
            return True
        return not timedelta(0) <= datetime.now(UTC) - then < timedelta(hours=24)

    async def _api(self, update: str, *args: str, timeout: float) -> dict:
        bin_path = self._ludusavi_bin()
        proc = await asyncio.create_subprocess_exec(
            bin_path, "--config", str(self.config), update, *args, "--api",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except (TimeoutError, asyncio.CancelledError) as stopped:
            # With the rclone it started: neither writes a save after this.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()
            if isinstance(stopped, asyncio.CancelledError):
                raise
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

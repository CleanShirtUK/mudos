#!/usr/bin/env python3
"""End-to-end Mudos stress test runner driving mudosd JSON-RPC on Steam Deck."""

from __future__ import annotations

import argparse
import json
import os
import select
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

SOCK = "/run/user/1000/mudos.sock"
DB = "/home/mudos/.local/share/mudos/library.db"
RESULTS = "/tmp/stress_results.jsonl"


class RpcClient:
    def __init__(self, path: str = SOCK) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(path)
        self.sock.setblocking(False)
        self._buf = b""
        self._seq = 0
        self.events: list[dict] = []

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def _read_lines(self, timeout: float) -> list[dict]:
        out: list[dict] = []
        r, _, _ = select.select([self.sock], [], [], timeout)
        if not r:
            return out
        try:
            chunk = self.sock.recv(65536)
        except BlockingIOError:
            return out
        if not chunk:
            raise EOFError("mudosd socket closed")
        self._buf += chunk
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return out

    def drain(self, timeout: float = 0.05) -> list[dict]:
        msgs = self._read_lines(timeout)
        for m in msgs:
            if "method" in m and "id" not in m:
                self.events.append(m)
        return msgs

    def call(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        self._seq += 1
        req_id = self._seq
        payload = (json.dumps({"id": req_id, "method": method, "params": params or {}}) + "\n").encode()
        self.sock.setblocking(True)
        self.sock.sendall(payload)
        self.sock.setblocking(False)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            msgs = self._read_lines(min(0.25, max(0.01, deadline - time.monotonic())))
            for m in msgs:
                if m.get("id") == req_id:
                    return m
                if "method" in m:
                    self.events.append(m)
        raise TimeoutError(f"RPC {method} timed out after {timeout}s")


def db_game(game_id: str) -> dict | None:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def wait_job(rpc: RpcClient, job_id: str, timeout: float = 1800.0) -> tuple[str, str]:
    deadline = time.monotonic() + timeout
    last_log = 0.0
    while time.monotonic() < deadline:
        rpc.drain(0.1)
        res = rpc.call("jobs.list", {}, timeout=15.0)
        jobs = res.get("result") or []
        job = next((j for j in jobs if j.get("id") == job_id), None)
        if not job:
            return "done", ""
        st = job.get("state", "")
        if st in ("done", "failed", "cancelled"):
            return st, str(job.get("error") or job.get("detail") or "")
        now = time.monotonic()
        if now - last_log > 15.0:
            pct = job.get("progress")
            pct_s = f"{pct*100:.0f}%" if isinstance(pct, (int, float)) and pct >= 0 else "..."
            print(f"    [job {job_id}] {st} {pct_s} {job.get('detail', '')}", flush=True)
            last_log = now
        time.sleep(0.5)
    return "timeout", f"job {job_id} timed out after {timeout}s"


EMU_ERROR_PATTERNS = (
    "romset is unknown",
    "romset is known",
    "failed to load content",
    "failed to open libretro core",
    "fatal error:",
    "required files are missing",
    "not found (tried in",
    "please make sure you are running",
    "is not a valid",
    "error loading",
    "failed to load iso",
    "failed to load disc",
    "could not open rom",
    "missing bios",
)


def retroarch_get_status() -> str:
    """Query RetroArch's built-in UDP command port (55355) for PLAYING vs CONTENTLESS."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.0)
        s.sendto(b"GET_STATUS\n", ("localhost", 55355))
        data, _ = s.recvfrom(4096)
        s.close()
        return data.decode("utf-8", "replace").strip()
    except OSError:
        return ""


def game_unit_errors(unit: str, since_sec: int = 30) -> str:
    """Scan the game's systemd scope journal for emulator/DRM errors that leave the process open."""
    if not unit:
        return ""
    try:
        out = subprocess.check_output(
            ["journalctl", "_UID=1000", f"_SYSTEMD_USER_UNIT={unit}.scope",
             "--since", f"{since_sec} seconds ago", "--no-pager", "-n", "60"],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
    except Exception:
        return ""
    hits = []
    for line in out.splitlines():
        low = line.lower()
        if any(pat in low for pat in EMU_ERROR_PATTERNS):
            hits.append(line.strip()[-180:])
    return " | ".join(hits[-3:])


def journal_tail(since_sec: int = 25) -> str:
    try:
        out = subprocess.check_output(
            ["journalctl", "_UID=1000", "_SYSTEMD_USER_UNIT=mudosd.service",
             "--since", f"{since_sec} seconds ago", "--no-pager", "-n", "12"],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
        return " | ".join(l.strip() for l in out.splitlines()[-5:] if l.strip())
    except Exception:
        return ""


def sample_gpu_frame(card: str = "/dev/dri/card1") -> bytes | None:
    """Grab a fast downscaled 160x100 RGB24 frame from DRM kmsgrab (~0.15s) to verify live rendering."""
    try:
        out = subprocess.check_output(
            ["ffmpeg", "-loglevel", "error", "-device", card, "-f", "kmsgrab", "-i", "-",
             "-vf", "hwmap=derive_device=vaapi,scale_vaapi=w=160:h=100:format=nv12,hwdownload,format=nv12,format=rgb24",
             "-frames:v", "1", "-f", "rawvideo", "-"],
            stderr=subprocess.DEVNULL, timeout=8,
        )
        return out if len(out) >= 160 * 100 * 3 else None
    except Exception:
        return None


def analyze_frames(f1: bytes | None, f2: bytes | None) -> dict:
    """Compute brightness, spatial variance, and inter-frame motion to catch black/hung screens."""
    if not f1:
        return {}
    n = len(f1)
    # Sample every 12th byte (~4000 samples) for instant O(1ms) pure-Python stats
    s1 = f1[::12]
    mean = sum(s1) / len(s1)
    var = sum((b - mean) ** 2 for b in s1) / len(s1)
    std = var ** 0.5
    diff = -1.0
    if f2 and len(f2) == n:
        s2 = f2[::12]
        diff = sum(abs(a - b) for a, b in zip(s1, s2)) / len(s1)
    return {"meanLuma": round(mean, 1), "stdLuma": round(std, 1), "frameDelta": round(diff, 2)}


def capture_shot(dest: str) -> bool:
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-device", "/dev/dri/card1", "-f", "kmsgrab", "-i", "-",
             "-vf", "hwmap=derive_device=vaapi,scale_vaapi=format=nv12,hwdownload,format=nv12",
             "-frames:v", "1", dest],
            check=True, timeout=10,
        )
        return os.path.isfile(dest)
    except Exception:
        return False


def gamescope_app_id(game_id: str) -> int:
    """The app id mudos-shell tags a game's windows with (Gamescope::appIdFor:
    FNV-1a over UTF-16 code units, 31 bits, never 0 or the home id)."""
    h = 2166136261
    data = game_id.encode("utf-16-le")
    for i in range(0, len(data), 2):
        h = ((h ^ (data[i] | data[i + 1] << 8)) * 16777619) & 0xFFFFFFFF
    h &= 0x7FFFFFFF
    return h + 1000 if h in (0, 0x6D756400) else h


def focused_app() -> int:
    try:
        out = subprocess.check_output(
            ["runuser", "-u", "mudos", "--", "env", "DISPLAY=:0", "xprop", "-root", "GAMESCOPE_FOCUSED_APP"],
            stderr=subprocess.DEVNULL, text=True, timeout=5)
        return int(out.rsplit("=", 1)[1].strip())
    except Exception:
        return -1


def session_crashes_since(start: int) -> list[str]:
    # Match executable names in the journal, independent of the localised
    # timestamp and column layout of coredumpctl list.
    output = subprocess.check_output(
        ["journalctl", "--since", f"@{start}", "--no-pager", "-o", "json",
         "--output-fields=COREDUMP_COMM", "MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1"],
        text=True, timeout=10)
    return [name for line in output.splitlines() if line.strip()
            if (name := json.loads(line).get("COREDUMP_COMM")) in {"gamescope", "mudos-shell"}]


def check_session(rec: dict, start: int) -> None:
    try:
        dumps = session_crashes_since(start)
    except (OSError, subprocess.SubprocessError, ValueError):
        if rec["status"] == "pass":
            rec["status"] = "journal_unavailable"
        return
    if dumps:
        rec["coredumps"] = dumps
        if rec["status"] == "pass":
            rec["status"] = "session_crash"


def test_game(
    rpc: RpcClient,
    game_id: str,
    storage_id: str,
    run_s: float,
    startup_timeout: float,
    install_timeout: float,
    uninstall_after: bool,
    screenshot_path: str = "",
) -> dict:
    g0 = db_game(game_id)
    if not g0:
        return {"gameId": game_id, "status": "missing", "error": "not in library.db"}
    was_installed = bool(g0["installed"])
    title = g0["title"]
    provider = g0["provider"]
    platform = g0["platform"]
    rec: dict = {
        "gameId": game_id, "title": title, "provider": provider, "platform": platform,
        "wasInstalled": was_installed, "storageId": storage_id,
        "installOk": True, "installSec": 0.0, "installError": "",
        "launchOk": False, "runSec": 0.0, "launchError": "",
        "quitOk": True, "uninstallOk": True, "status": "fail",
        "ts": int(time.time()),
    }
    print(f"==> [{provider}/{platform}] {title} ({game_id}) was_inst={was_installed} storage={storage_id or 'default'}", flush=True)

    # Clear leftover running game
    cur = rpc.call("library.running").get("result")
    if cur:
        rpc.call("library.quit")
        time.sleep(2)

    # 1. Install if needed
    if not was_installed:
        t0 = time.monotonic()
        params = {"gameId": game_id}
        if storage_id:
            params["storageId"] = storage_id
        r = rpc.call("library.install", params, timeout=30.0)
        if "error" in r:
            rec["installOk"] = False
            rec["installError"] = str(r["error"])
            rec["status"] = "install_fail"
            print(f"  INSTALL RPC ERROR: {r['error']}", flush=True)
            return rec
        job = r.get("result") or {}
        job_id = job.get("id", "")
        if job_id:
            st, err = wait_job(rpc, job_id, timeout=install_timeout)
            rec["installSec"] = round(time.monotonic() - t0, 1)
            if st != "done":
                rec["installOk"] = False
                rec["installError"] = f"{st}: {err}"
                rec["journal"] = journal_tail(30)
                rec["status"] = "install_fail"
                print(f"  INSTALL FAILED ({rec['installSec']}s): {rec['installError']}", flush=True)
                return rec
        # Small settle wait for DB update
        time.sleep(0.4)
        g1 = db_game(game_id)
        if not g1 or not g1["installed"]:
            rec["installOk"] = False
            rec["installError"] = "job done but installed=0 in library.db"
            rec["status"] = "install_fail"
            print(f"  INSTALL STATE MISMATCH: {rec['installError']}", flush=True)
            return rec
        rec["installSizeMB"] = round((g1.get("install_size") or 0) / (1024 * 1024), 1)
        print(f"  Installed in {rec['installSec']}s ({rec['installSizeMB']} MB)", flush=True)

    # 2. Launch (first-run Proton prefix setup can take 60-120s on Steam Deck)
    rpc.events.clear()
    t_launch = time.monotonic()
    r = rpc.call("library.launch", {"gameId": game_id}, timeout=240.0)
    if "error" in r:
        rec["launchError"] = str(r["error"])
        rec["journal"] = journal_tail(20)
        rec["status"] = "launch_fail"
        print(f"  LAUNCH RPC ERROR: {r['error']}", flush=True)
    else:
        # Poll running state and watch for game.failed events
        started = False
        failed_msg = ""
        exited_early = False
        start_time = None
        unit_name = ""
        ra_status = ""
        deadline = time.monotonic() + startup_timeout + run_s
        while time.monotonic() < deadline:
            rpc.drain(0.2)
            for ev in list(rpc.events):
                if ev.get("method") == "game.failed":
                    p = ev.get("params") or {}
                    failed_msg = str(p.get("message") or p.get("error") or p)
            if failed_msg:
                break
            st = rpc.call("library.running", {}, timeout=10.0).get("result")
            if st and st.get("gameId") == game_id:
                unit_name = st.get("unit") or unit_name
                phase = st.get("state") or st.get("phase") or "running"
                if not started and phase in ("running", "playing", "paused"):
                    started = True
                    start_time = time.monotonic()
                elif not started and time.monotonic() - t_launch > startup_timeout:
                    failed_msg = f"stuck in phase={phase} ({st.get('detail', '')}) after {startup_timeout}s"
                    break
                if started and start_time and (time.monotonic() - start_time) >= run_s:
                    # 1. Verify RetroArch actually loaded content (PLAYING, not CONTENTLESS / error screen)
                    ra_status = retroarch_get_status()
                    if ra_status:
                        rec["raStatus"] = ra_status
                        if "CONTENTLESS" in ra_status.upper():
                            failed_msg = f"emulator content failed to load ({ra_status})"
                            break
                    # 2. Check the game scope journal for fatal emulator/DRM errors while still running
                    if uerr := game_unit_errors(unit_name, since_sec=int(run_s + 20)):
                        failed_msg = f"emulator/game error: {uerr}"
                        break
                    # The frame must be the game's, not Mudos's launch screen:
                    # wait until gamescope has the game's app in front.
                    want = gamescope_app_id(game_id)
                    while focused_app() != want and time.monotonic() - t_launch < startup_timeout:
                        time.sleep(1)
                    if focused_app() != want:
                        failed_msg = "the game never came to the front (launch screen still showing)"
                        break
                    rec["inFrontSec"] = round(time.monotonic() - t_launch, 1)
                    f1 = sample_gpu_frame()
                    if f1 is None:
                        failed_msg = "could not sample the screen (no frame from kmsgrab)"
                        break
                    else:
                        metrics = {}
                        for _attempt in range(3):
                            time.sleep(1.5)
                            f2 = sample_gpu_frame()
                            metrics = analyze_frames(f1, f2)
                            # If f1 was a black boot transition but f2 already rendered, check f2 directly
                            if metrics.get("meanLuma", 99) < 3.0 and metrics.get("stdLuma", 99) < 2.0 and f2 is not None:
                                m2 = analyze_frames(f2, None)
                                if m2.get("meanLuma", 0) >= 3.0 or m2.get("stdLuma", 0) >= 2.0:
                                    metrics = {**m2, "frameDelta": metrics.get("frameDelta", 0.0)}
                                    break
                                f1 = f2
                                time.sleep(2.5)
                                continue
                            break
                        rec["video"] = metrics
                        if metrics.get("meanLuma", 99) < 3.0 and metrics.get("stdLuma", 99) < 2.0:
                            failed_msg = f"black/blank screen rendered after retries ({metrics})"
                            if screenshot_path:
                                capture_shot(screenshot_path)
                            break
                    if screenshot_path:
                        capture_shot(screenshot_path)
                    rec["launchOk"] = True
                    rec["runSec"] = round(time.monotonic() - t_launch, 1)
                    break
            else:
                if started:
                    exited_early = True
                    break
                # Wait briefly in case launch transitioned immediately to exit
                if time.monotonic() - t_launch > 3.0:
                    exited_early = True
                    break
            time.sleep(0.5)

        if failed_msg:
            rec["launchError"] = failed_msg
            rec["journal"] = journal_tail(25)
            rec["status"] = "launch_fail"
            print(f"  LAUNCH FAILED: {failed_msg}", flush=True)
        elif exited_early:
            rec["launchError"] = f"game exited early after {round(time.monotonic()-t_launch, 1)}s"
            rec["journal"] = journal_tail(25)
            rec["status"] = "launch_fail"
            print(f"  EXITED EARLY: {rec['launchError']}", flush=True)
        elif not rec["launchOk"]:
            rec["launchError"] = f"launch timed out after {round(time.monotonic()-t_launch, 1)}s"
            rec["journal"] = journal_tail(25)
            rec["status"] = "launch_fail"
            print(f"  LAUNCH TIMEOUT: {rec['launchError']}", flush=True)
        else:
            rec["status"] = "pass"
            print(f"  Rendered (ran smoothly, total {rec['runSec']}s)", flush=True)

        # 3. Quit cleanly
        if rpc.call("library.running", {}, timeout=10.0).get("result"):
            rpc.call("library.quit", {}, timeout=15.0)
            q_dead = time.monotonic() + 20.0
            while time.monotonic() < q_dead:
                if not rpc.call("library.running", {}, timeout=10.0).get("result"):
                    break
                time.sleep(0.5)
            if rpc.call("library.running", {}, timeout=10.0).get("result"):
                rec["quitOk"] = False
                print("  WARNING: game did not quit within 20s", flush=True)
            time.sleep(0.5)

    # 4. Uninstall if requested and was not originally installed
    if uninstall_after and not was_installed and rec["installOk"]:
        ur = rpc.call("library.uninstall", {"gameId": game_id}, timeout=20.0)
        if "error" in ur:
            rec["uninstallOk"] = False
            print(f"  UNINSTALL ERROR: {ur['error']}", flush=True)
        else:
            uj = (ur.get("result") or {}).get("id", "")
            if uj:
                st, err = wait_job(rpc, uj, timeout=180.0)
                if st != "done":
                    rec["uninstallOk"] = False
                    print(f"  UNINSTALL FAILED: {st}: {err}", flush=True)

    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("games", nargs="+")
    ap.add_argument("--storage", default="")
    ap.add_argument("--run-s", type=float, default=8.0)
    ap.add_argument("--startup-timeout", type=float, default=60.0)
    ap.add_argument("--install-timeout", type=float, default=1800.0)
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--shot-dir", default="")
    args = ap.parse_args()

    rpc = RpcClient()
    passed = failed = 0
    try:
        for idx, gid in enumerate(args.games):
            shot = ""
            if args.shot_dir and idx == 0:
                Path(args.shot_dir).mkdir(parents=True, exist_ok=True)
                safe = gid.replace(":", "_").replace("/", "_")
                shot = os.path.join(args.shot_dir, f"{safe}.png")
            t_start = int(time.time())
            rec = test_game(
                rpc, gid, args.storage, args.run_s, args.startup_timeout,
                args.install_timeout, args.uninstall, shot,
            )
            check_session(rec, t_start)
            with open(RESULTS, "a") as fh:
                fh.write(json.dumps(rec) + "\n")
            if rec["status"] == "pass":
                passed += 1
            else:
                failed += 1
    finally:
        rpc.close()
    print(f"BATCH SUMMARY: passed={passed} failed={failed} total={len(args.games)}", flush=True)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()

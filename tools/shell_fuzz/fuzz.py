#!/usr/bin/env python3
"""Random presses at the console's interface, looking for crashes and traps.

  fuzz.py build [SRC]                       build a copy of SRC/shell that sends its calls (SRC: this worktree)
  fuzz.py run --shell BIN [--seed N] ...    press at random until --steps, then report
  fuzz.py play --shell BIN --script FILE    a fixed list of actions (Python: rig.press("south"), rig.shot("x"))

The shell runs on its own X display, home, fake console service, fake input
engine and network namespace: nothing on this PC is touched or reached. The
same seed gives the same actions (their timing can still differ a little).
Needs Xvfb, unshare, python-xlib, Pillow.
"""
import argparse, asyncio, collections, json, os, random, re, shutil, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
HOME_APP = None

BUTTONS = "south east west north lb rb lt rt up down left right start select guide".split()
BAD = re.compile(r"TypeError|ReferenceError|RangeError|SyntaxError|Binding loop|callback error|Unable to assign|is not a function"
                 r"|Cannot (open|read)|QML .*(Error|error)|StackView.*|Maximum call|segfault|ASSERT|depth", re.I)
NOISE = re.compile(r"MESA|libEGL|glx|dbus|ERROR:.*(gpu|gl_|ozone|bus)|QtWebEngine|file:///nonexistent|Cannot open: file|SDL_Init")


class Daemon(threading.Thread):
    """A fake console service. delay, fail and mute change its manners while it runs."""
    def __init__(self, sock):
        super().__init__(daemon=True)
        import replies
        self.r, self.sock, self.delay, self.fail, self.mute = replies, sock, 0.0, 0.0, False
        self.over, self.calls, self.writers, self.slow = {}, [], set(), {}
        self.rng = random.Random(1)
        self.loop = asyncio.new_event_loop()
        self.up = threading.Event()

    def run(self):
        asyncio.set_event_loop(self.loop)
        self.server = None
        self.loop.run_until_complete(self._listen())
        self.loop.run_forever()

    async def _listen(self):
        if os.path.exists(self.sock): os.unlink(self.sock)
        self.server = await asyncio.start_unix_server(self._serve, self.sock, limit=2**26)
        self.up.set()

    async def _down(self, partial=False):
        if self.server: self.server.close(); self.server = None
        if os.path.exists(self.sock): os.unlink(self.sock)
        for w in list(self.writers):
            if partial: w.write(b'{"jsonrpc":"2.0","id":999999,"result":[{"id":"steam:1","title":"Half a li')
            try: await w.drain()
            except Exception: pass
            w.close()
        self.writers.clear()

    def do(self, coro): return asyncio.run_coroutine_threadsafe(coro, self.loop).result(5)
    def down(self, partial=False): self.do(self._down(partial))
    def start_again(self):
        if self.server is None: self.do(self._listen())

    async def _send(self, o):
        data = (json.dumps(o) + "\n").encode()
        for w in list(self.writers): w.write(data)
    def notify(self, method, params): self.do(self._send(dict(method=method, params=params)))

    async def _serve(self, r, w):
        self.writers.add(w)
        try:
            while line := await r.readline():
                m = json.loads(line)
                self.calls.append((time.time(), m["method"], m.get("params")))
                asyncio.create_task(self._answer(m, w))
        except (ConnectionError, asyncio.IncompleteReadError): pass
        finally: self.writers.discard(w)

    async def _answer(self, m, w):
        meth, p = m["method"], m.get("params") or {}
        wait = self.slow.get(meth, self.delay if meth != "session.hello" else 0)
        if wait: await asyncio.sleep(wait * (0.5 + self.rng.random()) if meth not in self.slow else wait)
        if self.mute and meth != "session.hello": return
        try:
            if meth in self.over:
                res = self.over[meth](p) if callable(self.over[meth]) else self.over[meth]
                if isinstance(res, dict) and set(res) == {"error"}: raise RuntimeError(res["error"])
            elif meth != "session.hello" and self.rng.random() < self.fail: raise RuntimeError("The console service had a problem")
            else: res = self.r.R[meth](p) if meth in self.r.R else None
            out = dict(id=m["id"], result=res)
        except Exception as e: out = dict(id=m["id"], error=dict(message=str(e)))
        try: w.write((json.dumps(out) + "\n").encode())
        except Exception: pass


class Engine(threading.Thread):
    """A fake input engine (mudos-inputd's shell socket): the controllers."""
    def __init__(self, sock):
        super().__init__(daemon=True)
        self.path, self.conn, self.held, self.mode = sock, None, set(), ""
        self.s = socket.socket(socket.AF_UNIX); self.s.bind(sock); self.s.listen(1)
        self.pads = [dict(id=1, name="Wireless Controller", style="xbox", touchpads=0, battery=80, wired=False, player=0)]
        self.up = threading.Event()
    def run(self):
        while True:
            try: c, _ = self.s.accept()
            except OSError: return
            self.conn = c; self.set_pads(self.pads); self.up.set()
            try:
                for line in c.makefile():
                    m = json.loads(line)
                    if m.get("t") == "mode": self.mode = m["mode"]      # "shell" or "game": who has the controllers
            except (OSError, ValueError): pass
    def send(self, **o):
        try: self.conn.sendall((json.dumps(o) + "\n").encode())
        except (OSError, AttributeError): pass
    def set_pads(self, pads): self.pads = pads; self.send(t="pads", pads=pads)
    def down(self, b, pad=1):
        if b in ("lt", "rt"): return self.axis(b, 32767, pad)      # the engine sends triggers as axes
        self.held.add((pad, b)); self.send(t="b", id=pad, b=b, v=1)
    def release(self, b, pad=1):
        if b in ("lt", "rt"): return self.axis(b, 0, pad)
        self.held.discard((pad, b)); self.send(t="b", id=pad, b=b, v=0)
    def axis(self, a, v, pad=1): self.send(t="a", id=pad, a=a, v=v)
    def drop(self):
        if self.conn: self.conn.shutdown(socket.SHUT_RDWR); self.conn.close()


class Rig:
    def __init__(self, shell, out, theme="liquid", size="1280x800", gamescope=True, conf="", art="", env=None):
        self.out = Path(out); self.out.mkdir(parents=True, exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(prefix="mudos-fuzz-")); self.shell = os.path.abspath(shell); self.theme, self.size, self.gamescope = theme, size, gamescope
        os.environ["MUDOS_FUZZ_ART"] = art or "/nonexistent"
        for d in ("config/mudos", "bin", "run", "home"): (self.tmp / d).mkdir(parents=True)
        (self.tmp / "run").chmod(0o700)
        for name in ("systemctl", "pkexec", "steam", "xdg-open"):   # nothing here may change this PC
            f = self.tmp / "bin" / name; f.write_text("#!/bin/sh\necho \"stub $0 $*\" >&2\n"); f.chmod(0o755)
        # No sound server here: each sound would hold the shell up for seconds as it fails to connect.
        (self.tmp / "config/mudos/mudos-shell.conf").write_text(f"[appearance]\ntheme={theme}\nsounds=false\n{conf}")
        self.unarchive()
        self.daemon = Daemon(str(self.tmp / "s")); self.engine = Engine(str(self.tmp / "in"))
        self.extra = env or {}
        self.procs, self.actions, self.t0, self.seen = [], [], time.time(), collections.Counter()
        self.first = {}
        r, w = os.pipe()
        self.procs.append(subprocess.Popen(["Xvfb", "-displayfd", str(w), "-screen", "0", size + "x24", "-nolisten", "tcp"],
                                           pass_fds=[w], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        os.close(w); self.display = ":" + os.fdopen(r).readline().strip()
        self.daemon.start(); self.daemon.up.wait(5); self.engine.start()

    def unarchive(self):
        """The shell leaves out its archived themes: put the one asked for among the player's own."""
        src = HERE.parents[1] / "shell/themes" / self.theme; dst = self.tmp / "data/mudos/themes" / self.theme
        o = json.loads((src / "theme.json").read_text()) if src.is_dir() else {"name": "Tabsy", "layout": "tabs"} if self.theme == "tabsy" else {}
        if src.is_dir() and not o.get("archived") or not o: return
        if src.is_dir(): shutil.copytree(src, dst)
        else: dst.mkdir(parents=True)
        o.pop("archived", None); (dst / "theme.json").write_text(json.dumps(o))

    def start(self, wait=True):
        env = {k: os.environ[k] for k in ("PATH", "LANG", "USER", "LOGNAME") if k in os.environ}
        env.update(PATH=f"{self.tmp}/bin:" + env["PATH"], HOME=str(self.tmp / "home"), DISPLAY=self.display, QT_FORCE_STDERR_LOGGING="1",
                   QT_LOGGING_RULES="mudos.backend.debug=true", PULSE_SERVER="none", SDL_AUDIODRIVER="dummy",
                   XDG_CONFIG_HOME=f"{self.tmp}/config", XDG_CACHE_HOME=f"{self.tmp}/cache", XDG_DATA_HOME=f"{self.tmp}/data",
                   XDG_STATE_HOME=f"{self.tmp}/state", XDG_RUNTIME_DIR=f"{self.tmp}/run", MUDOS_SOCKET=f"{self.tmp}/s",
                   MUDOS_INPUT_SOCKET=f"{self.tmp}/in", MUDOS_STATE_PROBE=f"{self.tmp}/probe", MUDOS_READONLY="1",
                   # this PC's own controllers are not ours to read
                   SDL_GAMECONTROLLER_IGNORE_DEVICES_EXCEPT="0xdead/0xbeef", SDL_JOYSTICK_HIDAPI="0", SDL_JOYSTICK_DISABLE_UDEV="1",
                   DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nonexistent", DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent",
                   QTWEBENGINE_DISABLE_SANDBOX="1", QT_QPA_PLATFORM="xcb", LIBGL_ALWAYS_SOFTWARE="1", LP_NUM_THREADS="6")
        if self.gamescope: env["GAMESCOPE_WAYLAND_DISPLAY"] = "fuzz-0"
        env.update(self.extra)
        self.log = self.out / "shell.log"; self.logpos = 0
        self.p = subprocess.Popen(["unshare", "-rn", "sh", "-c", "ip link set lo up; ip route add default dev lo; exec " + self.shell], env=env, stdout=open(self.log, "a"),
                                  stderr=subprocess.STDOUT, cwd=self.tmp)
        self.procs.append(self.p)
        if wait:
            end = time.time() + 40
            while time.time() < end and self.alive():
                s = self.state()
                if s.get("depth") and "Splash" not in s.get("focus", "") and s.get("page") not in ("", "QQuickItem", None): break
                time.sleep(.2)
            time.sleep(.5); self.resize(); time.sleep(.5)

    def resize(self, size=None):
        """Full screen, as the window manager would make it (there is none here)."""
        from Xlib import X, display
        if size: self.size = size
        w, h = map(int, self.size.split("x")); d = display.Display(self.display)
        for c in d.screen().root.query_tree().children:
            g = c.get_geometry()
            if c.get_attributes().map_state == X.IsViewable and g.width > 50: c.configure(x=0, y=0, width=w, height=h)
        d.sync(); d.close()

    def alive(self): return self.p.poll() is None
    def state(self):
        try: return json.loads((self.tmp / "probe").read_text())
        except (OSError, ValueError): return {}
    def rss(self):
        try: return int(re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{self.p.pid}/status").read_text())[1]) // 1024
        except (OSError, TypeError): return 0
    def note(self, what): self.actions.append((round(time.time() - self.t0, 2), what))
    def press(self, b, hold=.05, gap=.25, pad=1):
        self.note(b if hold < .2 else f"{b} held {hold:.1f}")
        self.engine.down(b, pad); time.sleep(hold); self.engine.release(b, pad); time.sleep(gap)
    def shot(self, name):
        f = self.out / f"{name}.png"
        # Window by window, as gamescope would lay them: the overlay only while it is shown.
        from PIL import Image
        from Xlib import X, Xatom, display
        from Xlib.ext import composite
        d = display.Display(self.display); root = d.screen().root; g = root.get_geometry()
        if not getattr(self, "redirected", False):
            root.composite_redirect_subwindows(composite.RedirectAutomatic); d.sync(); self.redirected = d; time.sleep(.6)
        page = Image.new("RGBA", (g.width, g.height), (0, 0, 0, 255)); opacity = d.intern_atom("_NET_WM_WINDOW_OPACITY")
        for w in root.query_tree().children:
            if w.get_attributes().map_state != X.IsViewable: continue
            o = w.get_full_property(opacity, Xatom.CARDINAL)
            if o and o.value[0] == 0: continue
            wg = w.get_geometry()
            if wg.width < 50 or wg.x < 0: continue
            raw = w.composite_name_window_pixmap().get_image(0, 0, wg.width, wg.height, X.ZPixmap, 0xffffffff).data
            im = Image.frombytes("RGBa" if wg.depth == 32 else "RGBX", (wg.width, wg.height), raw)
            im = im.convert("RGBA") if wg.depth == 32 else im.convert("RGB").convert("RGBA")
            bl, gr, re_, al = im.split(); page.alpha_composite(Image.merge("RGBA", (re_, gr, bl, al)))
        page.convert("RGB").save(f); return f
    def front(self, app=None):
        """What gamescope says is in front: the game (app None: whatever the shell asked for)."""
        from Xlib import X, Xatom, display
        d = display.Display(self.display); root = d.screen().root
        if app is None:
            p = root.get_full_property(d.intern_atom("GAMESCOPECTRL_BASELAYER_APPID"), Xatom.CARDINAL); app = p.value[0] if p else 0
        for a in ("GAMESCOPE_FOCUSED_APP", "GAMESCOPE_FOCUSED_WINDOW"): root.change_property(d.intern_atom(a), Xatom.CARDINAL, 32, [int(app)])
        d.sync(); d.close()
    def run_game(self, gid="steam:3", **kw):
        run = dict(gameId=gid, title="Star Ferry", state="running", **kw) if gid else None
        self.daemon.r.RUN[0] = run
        self.note(f"game {gid}"); self.daemon.notify("game.state", run)
    def errors(self):
        """New complaints in the shell's log since last asked."""
        with open(self.log, errors="replace") as f:
            f.seek(self.logpos); text = f.read(); self.logpos = f.tell()
        new = []
        for line in text.splitlines():
            if BAD.search(line) and not NOISE.search(line):
                key = re.sub(r"0x[0-9a-f]+|\d{3,}", "N", line)[:300]
                if key not in self.seen:
                    self.first[key] = [a for _, a in self.actions[-12:]]; new.append(line)
                self.seen[key] += 1
        return new
    def stop(self):
        for p in reversed(self.procs):
            if p.poll() is None: p.terminate()
            try: p.wait(4)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)
    def __enter__(self): self.start(); return self
    def __exit__(self, *a): self.stop()


# ---- the random run --------------------------------------------------------------
class Sim:
    """Makes the fake service behave: installs run, games start and stop."""
    def __init__(self, rig):
        self.rig, self.n, r = rig, 100, rig.daemon.r
        d = rig.daemon
        def later(s, f, *a): d.loop.call_later(s, lambda: asyncio.ensure_future(f(*a)))
        async def state(run): r.RUN[0] = run; await d._send(dict(method="game.state", params=run))
        now = lambda f, *a: asyncio.ensure_future(f(*a))
        def launch(p):
            g = r.find(p["gameId"])
            if not g: return {"error": "That game is gone"}
            now(state, dict(gameId=p["gameId"], title=g["title"], state="running")); return True
        def quit(p): later(.8, state, None); return True
        async def job(j, **k): j.update(k); await d._send(dict(method="job.changed", params=dict(j)))
        async def changed(g): await d._send(dict(method="library.changed", params=dict(games=[g], removed=[])))
        def install(p):
            g = r.find(p["gameId"])
            if not g: return {"error": "That game is gone"}
            self.n += 1; j = dict(id=self.n, gameId=g["id"], title=g["title"], kind="install", state="running", progress=0, rate=1e7); r.JOBS.append(j)
            async def tick(x):
                if j["state"] != "running": return
                if x >= 1: g.update(installed=True, installedOwn=True); await job(j, state="done", progress=1); await changed(g); return
                await job(j, progress=x); later(.5, tick, x + .12)
            later(.1, tick, 0); return dict(id=j["id"])
        def uninstall(p):
            g = r.find(p["gameId"])
            if g: g.update(installed=False, installedOwn=False); later(.2, changed, g)
            return True
        def set_job(state):
            def f(p):
                for j in r.JOBS:
                    if j["id"] == p.get("jobId", p.get("id")): later(.05, lambda j=j: job(j, state=state))
                return True
            return f
        d.over.update({"library.launch": launch, "library.quit": quit, "library.install": install, "library.uninstall": uninstall,
                       "jobs.cancel": set_job("cancelled"), "jobs.pause": set_job("paused"), "jobs.resume": set_job("running")})


def in_front(rig, stop):
    """Stands in for gamescope: what the shell asks for comes to the front a moment later."""
    while not stop.is_set():
        try: rig.front()
        except Exception: pass
        stop.wait(.4)


def settle(rig): time.sleep(.45)

# Added to the copy's Main.qml: what is in front, and whether the controller is on it.
PROBE = """
    function fuzzFocus(f) {
        const within = (it, top) => { for (; it; it = it.parent) if (it === top) return true; return false }
        const name = it => String(it).split("(")[0].replace(/_QML(TYPE)?_\\d+$/, "")
        const wrong = (what, it) => !it ? what + ": the controller is on nothing"
                                  : !it.visible ? what + ": the controller is on something hidden" : ""
        if (!bootSplash.done || startCover || launchCover || stopCover || quitting) return ""
        if (runningId) return !(guideOpen || overlayPowerOpen || overlayKeyboardOpen || overlayGameLink) ? ""
                            : wrong("over the game", overlay.activeFocusItem)
        const open = [["the no-controller screen", noController], ["the key question", remoteKeys], ["pairing", pairing], ["the notice", notices],
                      ["the power menu", powerMenu], ["the install question", installChoice]].filter(o => o[1].visible).sort((x, y) => y[1].z - x[1].z)
        if (!open.length && quickOpen) open.push(["Quick settings", homeQuick])
        if (!open.length && homeKeyboardOpen) open.push(["the keyboard", homeKeyboardLoader])
        if (!open.length && stack.currentItem) {
            open.push(["the page", stack.currentItem])
            const look = (it, deep) => { for (const c of it.children) if (c.visible) {      // its own sheet or dialog
                if (/^(OptionsSheet|ConfirmDialog)$/.test(name(c))) open.unshift([name(c) + " on the page", c])
                else if (deep) look(c, deep - 1) } }
            look(stack.currentItem, 4)
        }
        if (!open.length) return ""
        return wrong(open[0][0], f) || (within(f, open[0][1]) ? "" : open[0][0] + " is in front, but the controller is elsewhere")
    }
"""


def astray(rig):
    """The controller drives nothing, or something behind what is in front."""
    s = rig.state()
    return f"{s['astray']} ({s.get('focus')})" if s.get("astray") else None


def way_out(rig):
    """With everything answering: B must lead to a page's top level, and the d-pad must move something."""
    d = rig.daemon; d.start_again(); d.delay, d.fail, d.mute = 0, 0, False
    for pad, b in list(rig.engine.held): rig.engine.release(b, pad)
    for a in ("leftx", "lefty"): rig.engine.axis(a, 0)
    if not rig.engine.pads: rig.engine.set_pads([dict(id=1, name="Wireless Controller", style="xbox", touchpads=0, battery=80, wired=False, player=0)])
    if rig.daemon.r.RUN[0]:
        rig.run_game(None)
    time.sleep(2.5)
    for n in range(16):
        s = rig.state()
        if s.get("depth") == 1 and not any(s.get(k) for k in ("sheetsOpen", "guideOpen", "powerMenu", "pairing", "notice", "installChoice", "noController")): break
        rig.press("east", gap=.4)
    else:
        return f"B does not lead out: {json.dumps(rig.state())}"
    time.sleep(.5); rig.press("east", gap=.4); rig.press("east", gap=.4)    # a page's own keyboard or search
    look = lambda: tuple(rig.state().get(k) for k in ("focus", "focusRect", "selection", "page", "guideOpen"))
    before = look()
    for b in ("down", "right", "left", "up", "rb", "rb", "down", "right"):
        rig.press(b, gap=.35)
        if look() != before: return None
    return f"nothing moves: {json.dumps(rig.state())}"


def random_run(rig, seed, steps, check_every, chaos=True):
    rng = random.Random(seed); Sim(rig); d, e = rig.daemon, rig.engine; r = d.r
    stop = threading.Event(); threading.Thread(target=in_front, args=(rig, stop), daemon=True).start()
    nav = "south south south east down down up left right right lb rb west north lt rt start select".split()
    found, rss = [], [rig.rss()]
    def pads(*ids): e.held.clear(); e.set_pads([dict(id=i, name=f"Pad {i}", style=["xbox", "playstation", "nintendo"][i % 3], touchpads=0, battery=80, wired=False, player=i - 1) for i in ids])
    def mash():
        b = rng.choice("south east guide lb rb start west north".split()); n = rng.randint(3, 9); rig.note(f"mash {b} x{n}")
        for _ in range(n): e.down(b); time.sleep(.02); e.release(b); time.sleep(rng.choice([.02, .05, .1]))
    def two():
        a, b = rng.sample(BUTTONS[:-2], 2); rig.note(f"{a}+{b} together"); e.down(a); e.down(b); time.sleep(.05); e.release(b); e.release(a)
    def reorder():
        rig.note("library reordered"); g = rng.choice(r.GAMES); g["lastPlayed"] = time.time(); g["installed"] = rng.random() < .7
        d.notify("library.changed", dict(games=[g], removed=[]))
    def shrink():
        if len(r.GAMES) < 6: return
        g = r.GAMES.pop(rng.randrange(len(r.GAMES))); rig.note(f"library lost {g['id']}"); d.notify("library.changed", dict(games=[], removed=[g["id"]]))
    def bounce():
        rig.note("service restarts"); d.down(partial=rng.random() < .5); time.sleep(rng.choice([0, .3, 1.2])); d.start_again()
    def manners():
        d.delay, d.fail = rng.choice([(0, 0), (.4, 0), (2, 0), (0, .3), (1, .3)]); rig.note(f"service: delay {d.delay} fail {d.fail}")
    def unplug(): rig.note("pads gone"); pads(); time.sleep(rng.choice([.1, 1])); pads(*rng.choice([(1,), (2,), (1, 2)]))
    def game_stops():
        if r.RUN[0]: rig.run_game(None)
    def news(): d.notify("notice", dict(title=f"News {rng.randint(1, 3)}", text="Something happened.")); rig.note("notice")
    odd = [mash, mash, two, two, reorder, reorder, shrink, news] + ([bounce, manners, unplug, game_stops] if chaos else [])
    for n in range(1, steps + 1):
        if not rig.alive(): break
        x = rng.random()
        if x < .82: rig.press(rng.choice(nav), gap=rng.choice([.03, .12, .3, .6]))
        elif x < .86: rig.press("guide", hold=rng.choice([.05, .05, .9]), gap=rng.choice([.05, .4]))
        elif x < .88: rig.press(rng.choice(["down", "right", "left", "up", "rb"]), hold=rng.choice([.6, 1.5]))
        else: rng.choice(odd)()
        if n % check_every == 0:
            why = way_out(rig); rss.append(rig.rss())
            if why and rig.alive():
                rig.shot(f"stuck-{n:05d}"); found.append(dict(step=n, why=why, last=rig.actions[-check_every - 30:]))
                print(f"seed {seed} step {n}: {why[:260]}", flush=True)
                rig.p.terminate(); rig.p.wait(8); rig.start()       # on from a fresh shell
            rig.note(f"--- checked at {n}")
        if astray(rig):
            time.sleep(1.5); why = astray(rig)
            if why:
                rig.shot(f"astray-{n:05d}"); found.append(dict(step=n, why=why, last=rig.actions[-25:]))
                print(f"seed {seed} step {n}: {why[:260]}\n    after {[a for _, a in rig.actions[-12:]]}", flush=True); rig.press("guide", gap=.8)
        for line in rig.errors(): print(f"seed {seed} step {n}: {line[:300]}", flush=True)
    stop.set()
    if not rig.alive():
        found.append(dict(step=n, why=f"the shell stopped: {rig.p.returncode}", last=rig.actions[-80:])); print(f"seed {seed} step {n}: CRASH {rig.p.returncode}", flush=True)
    (rig.out / "result.json").write_text(json.dumps(dict(seed=seed, steps=n, theme=rig.theme, rss=rss, found=found, errors={k: dict(count=c, after=rig.first[k]) for k, c in rig.seen.items()}), indent=1, ensure_ascii=False))
    print(f"seed {seed} {rig.theme}: {n} steps, {len(found)} found, {len(rig.seen)} kinds of log error, memory {rss[0]} -> {rss[-1]} MB", flush=True)
    return found


def build(src):
    """A copy whose calls reach the fake service, though the shell is told to change nothing (MUDOS_READONLY)."""
    src = Path(src).resolve(); dst = src / "shell/build/fuzz"; dst.mkdir(parents=True, exist_ok=True)
    subprocess.run(["rsync", "-rl", "--checksum", "--delete", "--exclude", "/build", f"{src}/shell/", f"{dst}/"], check=True)
    f = dst / "src/backend.cpp"; old = "if (readOnly && !looks.contains(method) && !readsGameSettings)"; text = f.read_text()
    if text.count(old) != 1: sys.exit("backend.cpp has changed: update the read-only line in fuzz.py")
    f.write_text(text.replace(old, "if (false && !readsGameSettings)"))
    f = dst / "qml/Main.qml"; text = f.read_text()    # the whole way from the focused item up
    for was, now in (("it && parts.length < 5;", "it && parts.length < 40;"), ("    function describeItem(item) {", PROBE + "    function describeItem(item) {"),
                     ("focusInWindow: !!f", "astray: home.fuzzFocus(f), focusInWindow: !!f")):
        if text.count(was) != 1: sys.exit(f"Main.qml has changed: update {was!r} in fuzz.py")
        text = text.replace(was, now)
    f.write_text(text)
    subprocess.run(["cmake", "-S", dst, "-B", dst / "build", "-G", "Ninja"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["ninja", "-C", dst / "build"], check=True, stdout=subprocess.DEVNULL); print(dst / "build/mudos-shell")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="do", required=True)
    s.add_parser("build").add_argument("src", nargs="?", default=HERE.parents[1])
    for name in ("run", "play"):
        c = s.add_parser(name); c.add_argument("--shell", required=True); c.add_argument("--out", required=True)
        c.add_argument("--theme", default="liquid"); c.add_argument("--size", default="1280x800"); c.add_argument("--games", type=int, default=0)
        c.add_argument("--art", default=""); c.add_argument("--seed", type=int, default=1); c.add_argument("--steps", type=int, default=1000)
        c.add_argument("--check-every", type=int, default=60); c.add_argument("--calm", action="store_true", help="the service always answers"); c.add_argument("--script")
    a = p.parse_args()
    if a.do == "build": build(a.src); sys.exit()
    rig = Rig(a.shell, a.out, a.theme, a.size, art=a.art)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        if a.games: rig.daemon.r.GAMES[:] = rig.daemon.r.many(a.games)
        rig.start()
        if not rig.state(): sys.exit(f"the shell did not start: see {rig.log}")
        if rig.state().get("theme") != a.theme or "not installed" in rig.log.read_text(errors="replace"): sys.exit(f"not in the theme {a.theme}: see {rig.log}")
        if a.do == "play": exec(compile(Path(a.script).read_text(), a.script, "exec"), dict(rig=rig, time=time, Sim=Sim, way_out=way_out)); found = []
        else: found = random_run(rig, a.seed, a.steps, a.check_every, not a.calm)
    finally: rig.stop()
    sys.exit(1 if found else 0)

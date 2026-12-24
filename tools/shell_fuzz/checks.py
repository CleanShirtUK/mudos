#!/usr/bin/env python3
"""Faults found once, each played again in a real shell (see fuzz.py).

  checks.py --shell BIN [--theme blades] [--out DIR] [NAME ...]     all of them, or the ones named
"""
import argparse, json, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
import fuzz, replies

A = None


def rig(name, *pages, every=2500, wait=True):
    """A shell at Home, or with pages opened over it one after the other: (file, properties)."""
    env = {"MUDOS_PREVIEW_SEQ": json.dumps([dict(open=p, props=q) for p, q in pages]), "MUDOS_PREVIEW_STEP_MS": str(every)} if pages else None
    r = fuzz.Rig(A.shell, f"{A.out}/{name}-{A.theme}", theme=A.theme, art=A.art, env=env); r.start()
    if pages and wait: until(lambda: "preview: done" in r.log.read_text(errors="replace"), 20)
    time.sleep(.6); return r


def seen(r, wait=.6): time.sleep(wait); return r.state()
def asked(r, *methods): return [p for _, m, p in r.daemon.calls if m in methods]
def until(what, limit=8):
    end = time.time() + limit
    while time.time() < end:
        if what(): return True
        time.sleep(.1)
    return False
def play(r):
    """The first game's page, and Play."""
    r.press("south", gap=.2); assert until(lambda: r.state()["page"] == "GameDetailPage"), "the game's page did not open"
    time.sleep(1); n = len(asked(r, "library.launch")); r.press("south", gap=.2)
    assert until(lambda: len(asked(r, "library.launch")) > n, 4), "Play was not pressed"
def news(r): r.daemon.notify("notice", dict(title="News", text="Something happened."))


def notice_over_web_page():
    """A notice over a web page: A and B are the notice's, and the page stays."""
    r = rig("web", ("GameLinkPage.qml", dict(url="data:text/html,<a href='#x'>One</a><input>")))
    try:
        assert r.state()["page"].startswith("GameLinkPage"), r.state()
        r.press("west", gap=.5)                       # its pointer
        news(r); assert seen(r)["notice"]
        r.press("south", gap=.8); s = seen(r); assert not s["notice"], "A did not close the notice"
        r.press("west", gap=.5); news(r); seen(r)
        r.press("east", gap=.8); s = seen(r)
        assert s["page"].startswith("GameLinkPage"), "B closed the page behind the notice"
        assert not s["notice"], "B did not close the notice"
        r.press("east", gap=.5); r.press("east", gap=1); assert seen(r)["page"] == "HomePage", "the page did not get its buttons back"
    finally: r.stop()


def key_request_over_keyboard():
    """A computer asks to be let in while a password is typed: B refuses it."""
    r = rig("key", ("NetworkPage.qml", {})); ask = dict(id="k1", name="laptop", deviceName="Laptop", type="ed25519", fingerprint="SHA256:abc")
    r.daemon.over.update({"remote.rejectKey": lambda p: dict(pending=[]), "remote.approveKey": lambda p: dict(pending=[]), "remote.status": lambda p: dict(pending=[ask])})
    try:
        guide_x(r)   # Guide + X: the keyboard
        r.daemon.notify("remote.keyRequest", ask); seen(r); r.shot("asked")
        r.press("east", gap=1)
        assert asked(r, "remote.rejectKey"), "B went to the keyboard, not to the question"
        r.daemon.notify("remote.keyRequest", dict(ask, id="k2")); seen(r)
        guide_x(r)
        r.press("east", gap=1); assert len(asked(r, "remote.rejectKey")) == 2, "Guide + X put a keyboard over the question"
    finally: r.stop()


def guide_x(r): r.engine.down("guide"); r.press("west", gap=.1); r.engine.release("guide"); time.sleep(1)


def keyboard_over_quick_settings():
    """Guide + X with Quick settings open: no keyboard comes over it, and the panel keeps every button."""
    r = rig("quick")
    try:
        r.press("guide", gap=1); assert r.state()["guideOpen"]
        guide_x(r); r.shot("x"); r.press("east", gap=1)
        assert not r.state()["guideOpen"], "B went to a keyboard, not to Quick settings"
    finally: r.stop()


def install_question_over_keyboard():
    """An install's question arrives while the keyboard is up: the question has the controller."""
    replies.find("steam:3").update(installed=False, installedOwn=False)
    r = rig("typing", ("GameDetailPage.qml", dict(gameId="steam:3"))); d = r.daemon
    d.over["library.builds"] = lambda p: dict(builds=["linux", "windows"]); d.slow["library.builds"] = 4; d.over["library.install"] = lambda p: dict(id=9)
    try:
        r.press("south", gap=.5); assert until(lambda: asked(r, "library.builds"), 4), "Install was not pressed"
        guide_x(r); assert until(lambda: r.state()["installChoice"]); time.sleep(1); r.shot("asked")
        r.press("south", gap=1.2); assert asked(r, "library.install"), "A went to the keyboard, not to the question"
    finally: r.stop()


def in_a_game(r, method):
    d = r.daemon; d.over[method] = {"error": "It said no"}
    r.run_game(); r.front(); time.sleep(2.5); r.front(); time.sleep(.5)
    thawed = len(asked(r, "library.setFrozen"))
    r.press("guide", gap=1); assert seen(r)["guideOpen"], "the Guide did not open"; r.shot("guide")
    return thawed


def refused_quit():
    """Quit game, refused: the game gets the controller back."""
    r = rig("quit")
    try:
        in_a_game(r, "library.quit"); assert asked(r, "library.setFrozen")[-1]["frozen"] is True
        [r.press("down", gap=.15) for _ in range(9)]; r.shot("asked"); r.press("south", gap=1.5)
        if not asked(r, "library.quit"): r.press("south", gap=1.5)
        assert asked(r, "library.quit"), "Quit was not reached"
        assert until(lambda: asked(r, "library.setFrozen")[-1]["frozen"] is False, 4), "still frozen, with no controller"
        assert r.engine.mode == "game", "the game did not get the controller back"
    finally: r.stop()


def two_install_questions():
    """Install pressed on two games before either answers, and both ask something: one question after the other."""
    for g in ("steam:3", "gog:2"): replies.find(g).update(installed=False, installedOwn=False)
    r = rig("installs", *[("GameDetailPage.qml", dict(gameId=g)) for g in ("steam:3", "gog:2")], every=5000, wait=False); d = r.daemon
    d.over["library.builds"] = lambda p: dict(builds=["linux", "windows"]); d.over["library.install"] = lambda p: dict(id=9); d.slow["library.builds"] = 9
    try:
        for n in (1, 2):
            assert until(lambda: r.log.read_text(errors="replace").count("preview: step") >= n, 20), "no page"
            time.sleep(1.5); r.press("south", gap=.3); r.shot(f"install{n}")
        assert len(asked(r, "library.builds")) == 2, f"Install was pressed on {asked(r, 'library.builds')}"
        assert until(lambda: r.state()["installChoice"], 12); time.sleep(4); r.shot("question")
        for _ in range(2): r.press("south", gap=1.2)
        got = sorted(p["gameId"] for p in asked(r, "library.install"))
        assert got == ["gog:2", "steam:3"], f"asked to install only {got}"
        s = seen(r); assert not s["installChoice"], "a question is still open"
        assert "OptionsSheet" not in s["focus"], "the controller is on the closed question"
    finally: r.stop()


def old_start_ends_a_new_one():
    """The timers of a start that is over do not end the next one."""
    r = rig("starts"); d = r.daemon; n = []
    def launch(p): n.append(time.time()); return {"error": "Too late"} if len(n) == 1 else True
    d.over["library.launch"] = launch; d.slow.update({"library.launch": 33, "library.running": 60})
    try:
        play(r)
        assert until(lambda: r.state()["notice"], 36), "the first start did not fail"
        r.press("south", gap=.8); r.press("south", gap=1); assert len(asked(r, "library.launch")) == 2, "the second start was not asked for"
        until(lambda: r.state()["notice"], 14); r.shot("second")
        assert not r.state()["notice"], "the first start's timer ended the second"
    finally: r.stop()


def which_saves(r):
    """Play, and the game's saves changed in two places: the question, answered with A."""
    n = []
    def launch(p): n.append(p); return {"error": "Which saves?"} if len(n) == 1 else True
    r.daemon.over["library.launch"] = launch; r.daemon.slow["library.launch"] = 1.5
    play(r); r.daemon.notify("saves.conflict", dict(gameId="epic:1", title="Copper Sky", service="Steam", starting=True))
    assert until(lambda: r.state()["installChoice"]), "not asked which saves"
    time.sleep(2); return n


def saves_answer_never_comes():
    """Which saves to keep, answered, and then silence: not a start screen for good."""
    r = rig("saves"); d = r.daemon
    try:
        which_saves(r); d.mute = True; r.press("south", gap=1); assert asked(r, "saves.resolve"), "not answered"
        assert until(lambda: r.state()["notice"], 50), "the start screen is still up"
        d.mute = False; r.press("south", gap=.8); before = r.state()["selection"]; r.press("down", gap=1); assert r.state()["selection"] != before, "nothing moves"
    finally: r.stop()


def slow_saves_are_waited_for():
    """The same, with a service that answers everything else: a long sync is not given up on."""
    r = rig("sync"); d = r.daemon; d.slow["saves.resolve"] = 75; d.over["saves.resolve"] = lambda p: True
    try:
        n = which_saves(r); r.press("south", gap=1); assert asked(r, "saves.resolve"), "not answered"
        assert not until(lambda: r.state()["notice"], 68), "given up on while it was still syncing"
        assert until(lambda: len(n) == 2, 12), "the game did not start after the sync"
    finally: r.stop()


CHECKS = [notice_over_web_page, key_request_over_keyboard, keyboard_over_quick_settings, install_question_over_keyboard,
          refused_quit, two_install_questions, old_start_ends_a_new_one,
          saves_answer_never_comes, slow_saves_are_waited_for]

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--shell", required=True); p.add_argument("--theme", default="liquid"); p.add_argument("--art", default="")
    p.add_argument("--out", default=tempfile.gettempdir() + "/mudos-checks"); p.add_argument("names", nargs="*")
    A = p.parse_args()
    if len(A.names) == 1:
        try: next(f for f in CHECKS if f.__name__ == A.names[0])()
        except AssertionError as e: sys.exit(f"FAIL  {A.names[0]}: {str(e)[:300]}")
        print("ok   ", A.names[0]); sys.exit()
    def one(name):      # each in a process of its own: the fake service's answers are one set
        x = subprocess.run([sys.executable, __file__, "--shell", A.shell, "--theme", A.theme, "--art", A.art, "--out", A.out, name], capture_output=True, text=True)
        print((x.stdout if x.returncode == 0 else x.stderr).strip().splitlines()[-1], flush=True); return x.returncode == 0
    with ThreadPoolExecutor(3) as pool: good = list(pool.map(one, A.names or [f.__name__ for f in CHECKS]))
    sys.exit(0 if all(good) else 1)

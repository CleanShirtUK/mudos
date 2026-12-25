"""fuzz.py play --script: rows change under the finger, and A must not act on something the player didn't choose."""
import os
d = rig.daemon
calls = lambda *names: [(n, p) for _, n, p in d.calls if n in names]

def at(page, **props):
    """A fresh shell that opens this page by itself (its preview start)."""
    rig.p.terminate(); rig.p.wait(8); d.calls.clear()
    rig.extra = dict(MUDOS_PREVIEW_SEQ=json.dumps([dict(open=page, props=props)]), MUDOS_PREVIEW_STEP_MS="900000")
    rig.start(); end = time.time() + 20
    while page[:-4] not in str(rig.state().get("page")) and time.time() < end: time.sleep(.3)
    assert page[:-4] in str(rig.state().get("page")), rig.state()
    time.sleep(1); d.calls.clear()

import json
# Downloads: the first of three ends. The second was chosen, and stays chosen.
d.r.JOBS[:] = [dict(id=i, gameId=g, title=t, kind="install", state=s, stage="Downloading", progress=.4, rate=3e7)
               for i, g, t, s in ((1, "steam:5", "One", "running"), (2, "gog:8", "Two", "running"), (3, "xodus:9", "Three", "running"))]
for j in d.r.JOBS: j["pausable"] = True
d.over["jobs.pause"] = d.over["jobs.cancel"] = lambda p: True
at("DownloadsPage.qml")
rig.press("down", gap=.6)
d.r.JOBS[0].update(state="done", progress=1); d.notify("job.changed", dict(d.r.JOBS[0])); time.sleep(.8)
rig.press("south", gap=1)
got = calls("jobs.pause", "jobs.cancel"); print("downloads:", got)
assert all(2 in p.values() for _, p in got) and got, f"not the download that was chosen: {got}"

# A game's page: A twice on Install installs, and does nothing to the download it became.
d.r.JOBS.clear(); Sim(rig)
at("GameDetailPage.qml", gameId="steam:5")
for _ in range(2): rig.press("south", gap=.4)
time.sleep(1); got = [n for n, _ in calls("library.install", "jobs.pause", "jobs.cancel")]; print("install:", got)
assert got == ["library.install"], got

# A download that starts over after a pause (GOG's): asked first, on both pages, and "Keep" is chosen.
for page, props in (("DownloadsPage.qml", {}), ("GameDetailPage.qml", dict(gameId="gog:8"))):
    d.r.JOBS[:] = [dict(id=7, gameId="gog:8", title="Rook & Lantern", kind="install", state="running", stage="Downloading", progress=.4, rate=3e7, resumable=False)]
    at(page, **props)
    rig.press("south", gap=1); assert not calls("jobs.pause"), f"{page}: paused without asking"
    rig.shot("ask-" + page[:4]); rig.press("south", gap=.8); assert not calls("jobs.pause", "jobs.cancel"), f"{page}: A twice lost the download"
    rig.press("south", gap=.8); rig.press("down", gap=.4); rig.press("south", gap=.8); print("starts over:", calls("jobs.pause")); assert calls("jobs.pause") == [("jobs.pause", dict(jobId=7))]

# Its native version is downloading: the game's page shows that download.
d.over["ports.forGame"] = lambda p: [dict(slug="x", project="X", gameId="ports:x", how="", installed=False)]
d.r.JOBS[:] = [dict(id=8, gameId="ports:x", title="X", kind="install", state="running", stage="Downloading", progress=.4, rate=3e7)]
at("GameDetailPage.qml", gameId="steam:3"); rig.shot("port-running")

# First start: one failed answer must not skip setting up.
d.r.JOBS.clear(); rig.extra = {}; asked = []
def onboarding(p): asked.append(1); return {"error": "not ready"} if len(asked) == 1 else dict(done=False, libraryBuilt=False)
d.over["system.onboarding"] = onboarding
rig.p.terminate(); rig.p.wait(8); rig.start(); end = time.time() + 12
while "Onboarding" not in str(rig.state().get("page")) and time.time() < end: time.sleep(.3)
print("setup:", rig.state().get("page"), "asked", len(asked)); assert "Onboarding" in str(rig.state().get("page"))
print("ok")

"""fuzz.py play --script: a controller drops out and comes back with something open over the page.
B must still close it (it used to act on the page behind, and the sheet stayed up for good)."""
PAD = [dict(id=1, name="Wireless Controller", style="xbox", touchpads=0, battery=80, wired=False, player=0)]

def replug():
    rig.engine.set_pads([]); time.sleep(1.2); rig.engine.set_pads(PAD); time.sleep(1)

def closes(what):
    replug(); rig.press("east", gap=1)
    assert not rig.state()[what], f"{what}: B did not close it: {rig.state()}"
    print("ok", what)

Sim(rig)
rig.press("guide", gap=1); assert rig.state()["guideOpen"]
closes("guideOpen")
rig.daemon.over["storage.list"] = lambda p: dict(drives=[dict(id=i, name=n, ready=True, free=3e11, total=5e11) for i, n in (("internal", "Internal"), ("sd", "SD card"))],
                                                 defaultId="internal", alwaysAsk=True)
rig.press("rb", gap=1); rig.press("rb", gap=1); rig.press("south", gap=1.5); rig.press("south", gap=1.5)   # Available, a game, Install
assert rig.state()["installChoice"], rig.state()
closes("installChoice")

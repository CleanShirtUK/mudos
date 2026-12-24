"""fuzz.py play --script: a notice opens while a game is starting, and the start then fails.
Once it is closed the d-pad must work (the controller stayed with the start screen for good)."""
d = rig.daemon
d.slow["library.launch"] = 3
d.over["library.launch"] = lambda p: {"error": "It could not start"}
rig.press("south", gap=1.2); rig.press("south", gap=.8)                      # a game's page, Play
d.notify("notice", dict(title="Copper Sky: saves did not sync", text="The server did not answer."))
time.sleep(.6); rig.press("south", gap=4)                                    # closed before the start fails
while rig.state()["notice"]: rig.press("south", gap=.8)
before = rig.state()["selection"], rig.state()["focus"]
rig.press("down", gap=.8)
after = rig.state()["selection"], rig.state()["focus"]
assert before != after, f"nothing moves: {after}"
print("ok")

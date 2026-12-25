"""What the fake console service answers, by method."""
import os, time
A = "file://" + os.environ.get("MUDOS_FUZZ_ART", "/nonexistent") + "/"
NOW = time.time()
RUN = [None]
def game(i, title, provider="steam", installed=True, **kw):
    g = dict(id=f"{provider}:{i}", provider=provider, title=title, platform="pc", installed=installed, installedOwn=installed,
             installSize=(20 + i * 7) * 10**9 if installed else 0, downloadSize=(12 + i * 5) * 10**9, art=dict(cover=f"{A}c{i%6}.png", hero=f"{A}h{i%6}.png", landscape=f"{A}h{i%6}.png"),
             lastPlayed=NOW - i * 90000 if installed else 0, playtime=3600 * (i + 2) if installed else 0, addedAt=NOW - i * 5000, installedAt=NOW - i * 5000,
             genres=["Action", "Adventure"], modes=["Single player", "Co-op"], developer="Night Kiln Studio", year=2019 + i % 6, rating=80 + i,
             description="A lone courier crosses a drowned city to deliver one last letter. Every bridge is a choice, and every choice is remembered. Explore at your own pace.",
             compat=dict(label="Verified", tone="good", plain="Runs well", plainTone="good", deckLabel="Steam Deck: Verified", upstream="ProtonDB: Gold"))
    g.update(kw); return g
GAMES = [game(0, "Harbour Lights"), game(1, "Copper Sky", "epic"), game(2, "The Long Orchard", "gog"), game(3, "Star Ferry", favourite=True, platform="windows", genres=["Role-playing", "Adventure", "Strategy"], developer="Meridian Lantern Interactive", storageId="sd", storageName="SD card", playtime=3600*142+1860, lastPlayed=NOW-86400*3, compat=dict(label="Playable", tone="warn", plain="Runs with small problems", upstream="ProtonDB: Gold, Steam Deck: Playable")), game(4, "Paper Kingdoms", "xodus", gamePass=True),
         game(10, "Mega Marsh", "romm", platform="genesis"), game(11, "Coin Harbour", "romm", platform="gamecube"), game(5, "Night Kiln", installed=False), game(6, "Tidebreaker", "battlenet", installed=False), game(7, "Glass Mountain", "epic", installed=False),
         game(8, "Rook & Lantern", "gog", installed=False), game(9, "Emberfall", "xodus", installed=False, partnerLauncher="battlenet", partnerGuidedInstall=True, partnerAccountSignedIn=True, partnerXboxLinked=True, partnerClientReady=True, gamePass=True)]
def prov(i, n, **k): return dict(id=i, name=n, available=True, needsAccount=True, settled=True, installed=True, signedIn=True, account=dict(name="player"), games=3, kind="store", client=dict(signedIn=True, installed=True), **k)
PROV = [prov("steam", "Steam"), prov("epic", "Epic Games"), prov("gog", "GOG"), prov("xodus", "Xbox"), prov("battlenet", "Battle.net")]
WIFI = dict(available=True, enabled=True, connected="Home Network", signal=72, ip="192.168.1.5", networks=[dict(ssid="Home Network", signal=72, secured=True, active=True, saved=True), dict(ssid="Neighbour", signal=41, secured=True, active=False, saved=False), dict(ssid="Cafe", signal=30, secured=False, active=False, saved=False)])
NET = dict(available=True, state="wifi", online=True, wifiEnabled=True, hasWifi=True, connection="Home Network", kind="wifi", address="192.168.1.5", signal=72)
BT = dict(available=True, powered=True, discovering=False, devices=[dict(name="Wireless Controller", address="AA", connected=True, paired=True, isController=True), dict(name="Headphones", address="BB", connected=False, paired=True, isController=False)])
BAT = dict(present=True, percent=64, status="Discharging", charging=False, watts=11.4, minutesRemaining=135)
HAND = dict(supported=True, model=dict(id="steam-deck-oled", name="Steam Deck OLED"), battery=BAT, brightness=dict(available=True, percent=60, device="x"), tdp=dict(watts=12, minW=3, maxW=15, available=True), display=dict(refreshHz=60, optionsHz=[45, 60, 90]))
JOBS = [dict(id=1, gameId="epic:7", title="Glass Mountain", kind="install", state="running", stage="Downloading", progress=0.42, rate=38e6)]
AUDIO = dict(available=True, volume=55, muted=False, sinks=[dict(id="1", name="Speakers", active=True), dict(id="2", name="HDMI", active=False)], defaultSink="Speakers")
R = {
 "session.hello": lambda p: dict(running=RUN[0], jobs=JOBS),
 "library.list": lambda p: GAMES, "library.providers": lambda p: PROV,
 "system.onboarding": lambda p: dict(done=True, libraryBuilt=True), "system.info": lambda p: dict(profile="handheld", canSuspend=True, version="1.0"),
 "system.idleSettings": lambda p: dict(dimMinutes=0, offMinutes=0, sleepMinutes=0, canSleep=True),
 "social.overview": lambda p: dict(networks=[dict(id="steam", name="Steam", signedIn=True)], friends=[dict(key="steam:1", name="Robin", state="ingame", game="Star Ferry", network="steam"), dict(key="steam:2", name="Sam", state="online", network="steam")], unread=0, ready=True),
 "system.audioStatus": lambda p: AUDIO, "system.wifiStatus": lambda p: WIFI, "system.bluetoothStatus": lambda p: BT,
 "network.status": lambda p: NET, "network.scan": lambda p: WIFI["networks"], "handheld.status": lambda p: HAND, "streaming.status": lambda p: dict(installed=True, enabled=False),
 "jobs.list": lambda p: JOBS, "ports.forGame": lambda p: [], "library.builds": lambda p: dict(builds=["windows"]), "gamepad.profiles": lambda p: [],
 "storage.list": lambda p: dict(drives=[dict(id="internal", name="Internal", ready=True, default=True, free=3e11)], defaultId="internal", alwaysAsk=False),
 "library.install": lambda p: dict(id=9), "perfoverlay.status": lambda p: dict(level=0), "remote.status": lambda p: dict(pending=[]),
 "achievements.forGame": lambda p: dict(total=40, unlocked=17, sourceName="Steam"), "saves.status": lambda p: dict(supported=True, state="synced", service="steam", serviceName="Steam Cloud", syncedAt=NOW - 7200),
}
R.update({
 "gamepad.buttons": lambda p: dict(mode="names"), "gamepad.setButtons": lambda p: dict(mode="positions"),
 "remote.status": lambda p: dict(enabled=False, pending=[], keys=[], logs=[]), "remote.setEnabled": lambda p: dict(enabled=True, pending=[], keys=[], logs=[]),
 "perfoverlay.status": lambda p: dict(level=0, liveLevel=0, levels=[dict(id=i, name=n) for i, n in enumerate(["Off", "FPS", "Compact", "Detailed", "Full"])]),
 "perfoverlay.set": lambda p: dict(level=p["level"], liveLevel=p["level"], levels=[dict(id=i, name=n) for i, n in enumerate(["Off", "FPS", "Compact", "Detailed", "Full"])]),
 "streaming.setEnabled": lambda p: dict(installed=True, enabled=p["enabled"]), "system.bluetoothSetPowered": lambda p: dict(BT, powered=p["powered"]),
 "handheld.setRefreshRate": lambda p: dict(HAND, display=dict(refreshHz=p["hz"], optionsHz=[45, 60, 90])), "handheld.setTdp": lambda p: dict(HAND, tdp=dict(HAND["tdp"], watts=p["watts"])),
 "handheld.setBrightness": lambda p: dict(HAND, brightness=dict(available=True, percent=p["percent"], device="x")), "system.setVolume": lambda p: dict(AUDIO, volume=p["volume"]),
 "perfoverlay.cycle": lambda p: dict(level=0, liveLevel=1, levels=[]), "social.send": lambda p: True, "library.setFavourite": lambda p: True,
 "metadata.status": lambda p: dict(sgdb=True, igdb=False, running=False, total=0, done=0, matched=0), "saves.homeStatus": lambda p: dict(on=True, configured=True, host="nas", port=22, user="me", folder="saves"),
 "achievements.retroStatus": lambda p: dict(username="player", emulators=True, apiKey=False),
})
# G4DATA
DRV=[dict(id="internal",name="Internal",ready=True,default=True,free=3e11,total=5e11,kind="internal"),dict(id="sd",name="SD card",ready=True,default=False,free=2e11,total=5e11,kind="sdcard",removable=True,canEject=True),dict(id="usb",name="USB drive",ready=False,needsFormat=True,devName="sdb",device="/dev/sdb",kind="usb",total=1e12)]
HW=dict(available=True,cores=dict(cpus=12,mode="off"),cpu=dict(stock=True),gpu=dict(maxMhz=1600),fan=dict(preset="balanced"),cu=dict(activeCus=24),memory=dict(gttGb=12),tools=dict())
FR=dict(key="steam:1",name="Robin",state="ingame",game="Star Ferry",gameId="steam:3",installed=True,network="steam",canChat=True)
R.update({
 "storage.list":lambda p:dict(drives=DRV,defaultId="internal",alwaysAsk=False),
 "runners.list":lambda p:dict(installed=[dict(id="GE-10",name="GE-Proton10",source="Mudos",default=True),dict(id="GE-9",name="GE-Proton9",source="Mudos",removable=True)],families=[dict(id="ge-proton",name="GE-Proton")]),
 "runners.available":lambda p:[dict(tag="GE-Proton11",size=5e8)],
 "runners.game":lambda p:dict(proton="",launchArgs="",env={"A":"1"},toggles={},installed=[]),"runners.setGame":lambda p:dict(proton="",launchArgs="",env={},toggles={"hdr":True},installed=[]),
 "tuning.forGame":lambda p:None,"system.timezone":lambda p:dict(zone="Europe/London",suggested="Europe/Paris",chosen=True,zones=[dict(id="Europe/London",region="Europe",city="London",offset="UTC+0"),dict(id="Europe/Paris",region="Europe",city="Paris",offset="UTC+1")]),
 "updates.status":lambda p:dict(channel="main",installed={},packages=3,packagesAvailable=True,mudosAvailable=True,release=dict(tag="v1"),checked=NOW,run={},restart=""),
 "bc250.status":lambda p:HW,"bc250.setFanPreset":lambda p:dict(HW,fan=dict(preset=p["preset"])),"kyty.status":lambda p:dict(installed=False),
 "framegen.status":lambda p:dict(layer=True,losslessInstalled=True,losslessOwned=True,settings=dict(multiplier=2,flowScale=1.0,performance=False),multipliers=[2,3,4]),
 "companion.startPairing":lambda p:dict(running=True,devices=[dict(id="d1",name="Phone")],url="http://x",pairUrl="http://x/p",pairPin="1234",pairExpires=NOW+600),
 "companion.status":lambda p:dict(running=True,devices=[dict(id="d1",name="Phone")],url="http://x"),
 "streaming.status":lambda p:dict(installed=True,enabled=True,name="mudos",address="1",devices=[dict(id="s1",name="Tablet")]),
 "social.open":lambda p:[],"social.history":lambda p:[],"social.quick":lambda p:[],
 "store.artOptions":lambda p:[],"mods.status":lambda p:dict(mods=[],archives=[]),"saves.homeStatus":lambda p:dict(on=True,configured=True,host="nas",port=22,user="me",folder="saves"),
})
def wifi_set(p):
    WIFI.update(enabled=p["enabled"], connected="Home Network" if p["enabled"] else ""); return WIFI
def net_set(p):
    NET.update(wifiEnabled=p["enabled"], online=p["enabled"], state="wifi" if p["enabled"] else "off"); return NET
R["system.wifiSetEnabled"] = wifi_set; R["network.setWifiEnabled"] = net_set

# --- what a page needs that the preview's table leaves out, and calls that change something ---
CARD = lambda i, **k: dict(dict(id=f"steam:9{i}", title=f"Store game {i}", art=f"{A}h{i%6}.png", price="£9.99", offers=[dict(store="steam", price="£9.99")]), **k)
def storage(p): return dict(free=2e11, used=3e11, total=5e11)
def find(gid): return next((g for g in GAMES if g["id"] == gid), None)
R.update({
 "system.storage": storage, "library.emulatorSettings": lambda p: [], "library.refresh": lambda p: True, "library.running": lambda p: RUN[0],
 "store.home": lambda p: dict(sections=[dict(id=i, title=t, items=[CARD(n) for n in range(6)]) for i, t in (("free", "Free to keep"), ("deals", "Deals"), ("new", "New"))], unavailable=[]),
 "store.search": lambda p: dict(items=[CARD(n) for n in range(9)], unavailable=[]),
 "store.game": lambda p: dict(CARD(1), about="A game.", offers=[dict(store="steam", price="£9.99", url="https://example.invalid/")]),
 "store.media": lambda p: dict(screenshots=[], trailers=[]), "store.trailer": lambda p: None,
 "gamepad.layouts": lambda p: [], "gamepad.game": lambda p: dict(gameId=p.get("gameId"), profile=None, profiles=[]), "perfoverlay.game": lambda p: dict(level=0),
 "framegen.game": lambda p: dict(enabled=False), "compat.forGame": lambda p: None, "metadata.artOptions": lambda p: [],
 "library.setupStatus": lambda p: dict(state="done", stage="", games=14, artwork={}, stores={}), "library.installState": lambda p: dict(installed=False),
 "seed.status": lambda p: dict(pendingAccounts=False, accounts=[]), "ports.ready": lambda p: [], "mods.categories": lambda p: [],
 "system.setMuted": lambda p: dict(AUDIO, muted=p["muted"]), "library.setFrozen": lambda p: True, "social.watch": lambda p: True,
})
def flat(prefix, n=16): return {f"{prefix}{i}": None for i in range(n)}
def many(n):
    """A library of n games, its first entries the awkward ones."""
    names = ["", "🎮🔥 Emoji Quest 👨‍👩‍👧", "لعبة الرجل العجوز", "<b>Bold</b><img src='x'> &amp; <h1>Big</h1>", "W" * 300, "Longword " * 34, "a\nb\tc", "\u202eReversed", "%1 %2 %n", "'\"\\", "Ünïcödé Ångström", "漢字のゲーム"]
    out = []
    for i in range(n):
        g = game(1000 + i, names[i] if i < len(names) else f"Game number {i}", ["steam", "epic", "gog", "romm", "xodus"][i % 5], installed=i % 3 != 1)
        if i % 7 == 0: g["art"] = {}
        if i % 11 == 3:
            for k in ("description", "compat", "genres", "modes", "developer", "year", "rating", "playtime", "lastPlayed", "art", "installSize"): g[k] = None
        if i % 13 == 5: g = dict(id=g["id"], provider=g["provider"], title=g["title"], installed=g["installed"])
        out.append(g)
    return out

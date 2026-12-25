pragma Singleton
import QtQuick
import QtCore
import Mudos

// The console's own sounds (docs/ui-sounds.md). A theme carries
// sounds/<id>.wav, or <id>-1.wav, -2, -3 to vary a repeated one; the base
// theme has the defaults, for an id the theme has no file of its own for (its
// files and the base's are never mixed). An id with no file plays nothing, so
// sounds can arrive one at a time. Motion.cue() plays a beat's sound; anything else
// calls play(id). All are loaded up front, so the first press is not late. A
// sound that cannot be heard at once is not played (SoundPlayer).
QtObject {
    id: sounds

    property Settings store: Settings {
        category: "appearance"
        property bool sounds: true
        property real soundLevel: 0.6
    }
    property bool enabled: store.sounds
    onEnabledChanged: { store.sounds = enabled; load() }
    property real level: store.soundLevel
    onLevelChanged: store.soundLevel = level

    readonly property var ids: [
        "boot", "boot-wait",
        "move", "move-shelf", "edge", "wrap", "space-left", "space-right", "regroup", "chip", "letter-jump",
        "confirm", "back", "denied", "toggle-on", "toggle-off", "slider", "favourite",
        "page-open", "page-close", "dialog-open", "dialog-close", "sheet-open", "sheet-close",
        "quick-open", "quick-close", "guide-open", "guide-close",
        "launch", "launch-stage", "return", "install-start", "install-done", "install-failed", "update-ready",
        "toast", "toast-friend", "achievement", "achievement-rare", "error", "screenshot",
        "controller-on", "controller-off", "controller-low", "sleep", "wake", "power-off",
        "key", "key-delete", "key-submit", "pin-digit", "pin-wrong", "paired"
    ]
    // While a game is in front only these play (over the game's own sound).
    readonly property var overGame: ["guide-open", "guide-close", "achievement", "achievement-rare", "screenshot",
                                     "toast-friend", "controller-on", "controller-off", "controller-low"]
    // Shortest time between two of the same, ms. A held direction or key
    // repeats every 70 ms (Gamepad): every other step is heard, a calm patter
    // and not a buzz. Separate presses are slower than this.
    readonly property var gaps: ({ "move": 110, "move-shelf": 110, "letter-jump": 110, "slider": 110,
                                   "key": 110, "key-delete": 110,
                                   "space-left": 180, "space-right": 180, "edge": 200 })
    property var playedAt: ({})
    property url last
    // id (and id-short) -> the files to choose from
    property var effects: ({})
    property bool begun: false
    // Once the first picture is on the screen (Main.qml): nothing about sound
    // comes before that. The rest happens on SoundPlayer's own thread.
    function begin() { if (!begun) { begun = true; load() } }
    function load() {
        if (!begun) return
        const out = {}, all = []
        const files = name => [name, name + "-1", name + "-2", name + "-3"].map(v => "sounds/" + v + ".wav")
        for (const id of enabled ? ids : []) {
            const own = [...files(id), ...files(id + "-short")].some(f => Themes.asset(f).toString() !== "")
            for (const name of [id, id + "-short"]) {
                const urls = files(name).map(f => own ? Themes.asset(f) : Themes.assetOrBase(f)).filter(u => u.toString() !== "")
                if (urls.length) { out[name] = urls; all.push(...urls) }
            }
        }
        effects = out
        last = ""
        SoundPlayer.load(all)
    }
    property Connections watch: Connections {
        target: Themes
        function onChanged() { sounds.load() }
    }

    // `short`: the shorter version, when there is one (reduced motion, or the
    // same event again in quick succession).
    function play(id, short) {
        if (!enabled || level <= 0) return
        if (Gamescope.gameInFront && !overGame.includes(id)) return
        const list = ((short || Motion.reduced) && effects[id + "-short"]) || effects[id]
        if (!list || !list.length) return
        const now = Date.now(), since = now - (playedAt[id] || 0)
        if (since >= 0 && since < (gaps[id] || 0)) return
        // One press, one sound: what it leads to (a page, a question, the
        // game) is heard, and not the press on top of it. No waiting: the
        // lesser one is stopped before it is heard.
        const rank = lesser.includes(id) ? 0 : id.endsWith("-close") ? 1 : 2
        if (turn) {
            if (rank <= turn.rank) return
            SoundPlayer.stop(turn.effect)
        } else Qt.callLater(endTurn)
        playedAt[id] = now
        // Another variant each time.
        const others = list.length > 1 ? list.filter(e => e.toString() !== last.toString()) : list
        const e = others[Math.floor(Math.random() * others.length)]
        last = e
        turn = { rank: rank, effect: e }
        SoundPlayer.play(e, level, id === "boot-wait")
    }
    readonly property var lesser: ["move", "move-shelf", "edge", "wrap", "slider", "confirm", "back"]
    property var turn: null     // what has played since the last press or event
    function endTurn() { turn = null }
    // Called as a direction is pressed on a view that moves itself (a grid):
    // sounds the step it then takes, or the edge. A selection that moves for
    // another reason (new games, a filter) stays silent.
    function step(view, event, list) {   // list: a plain one, up and down only; "across": left and right only
        if (!(list === true ? [] : [Qt.Key_Left, Qt.Key_Right]).concat(list === "across" ? [] : [Qt.Key_Up, Qt.Key_Down]).includes(event.key)) return
        const from = view.currentIndex, held = event.isAutoRepeat
        Qt.callLater(() => {
            if (!view || !view.activeFocus) return
            const by = Math.abs(view.currentIndex - from)
            if (by) play(by > 1 ? "move-shelf" : "move")
            else if (!held) play("edge")
        })
    }
    // How long to leave a sound before the console goes quiet: 0 when it won't
    // be heard (off, silent, no file, no sound server).
    function lead(id, ms) {
        return enabled && level > 0 && !Gamescope.gameInFront
               && (effects[id] || []).some(e => SoundPlayer.ready(e)) ? ms : 0
    }
    // Only boot-wait goes on until it is stopped.
    function stop(id) { for (const e of effects[id] || []) SoundPlayer.stop(e) }
}

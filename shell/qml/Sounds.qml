pragma Singleton
import QtQuick
import QtCore
import QtMultimedia
import Mudos

// The console's own sounds (docs/ui-sounds.md). A theme carries
// sounds/<id>.wav, or <id>-1.wav, -2, -3 to vary a repeated one; the base
// theme has the defaults, for an id the theme has no file of its own for (its
// files and the base's are never mixed). An id with no file plays nothing, so
// sounds can arrive one at a time. Motion.cue() plays a beat's sound; anything else
// calls play(id). All are loaded up front, so the first press is not late.
QtObject {
    id: sounds

    property Settings store: Settings {
        category: "appearance"
        property bool sounds: true
        property real soundLevel: 0.6
    }
    property bool enabled: store.sounds
    onEnabledChanged: if (made) { store.sounds = enabled; load() }
    property bool made: false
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
    property var last: null
    // id (and id-short) -> the SoundEffects to choose from
    property var effects: ({})
    property Component maker: Component { SoundEffect {} }
    function load() {
        for (const k in effects) for (const e of effects[k]) e.destroy()
        const out = {}
        // Off loads nothing: where no sound server answers, each load holds the
        // whole interface up for seconds, and this is the way out of that.
        if (!enabled) { effects = out; last = null; return }
        const files = name => [name, name + "-1", name + "-2", name + "-3"].map(v => "sounds/" + v + ".wav")
        for (const id of ids) {
            const own = [...files(id), ...files(id + "-short")].some(f => Themes.asset(f).toString() !== "")
            for (const name of [id, id + "-short"]) {
                const urls = files(name).map(f => own ? Themes.asset(f) : Themes.assetOrBase(f)).filter(u => u.toString() !== "")
                if (urls.length) out[name] = urls.map(u => maker.createObject(sounds, {
                    source: u, loops: id === "boot-wait" ? SoundEffect.Infinite : 1 }))
            }
        }
        effects = out
        last = null
    }
    property Connections watch: Connections {
        target: Themes
        function onChanged() { sounds.load() }
    }
    // The saved choice arrives after this object is made: read it first, or
    // every sound is loaded only to be thrown away.
    Component.onCompleted: { enabled = String(store.value("sounds", true)) !== "false"; made = true; load() }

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
            turn.effect.stop()
        } else Qt.callLater(endTurn)
        playedAt[id] = now
        // Another variant each time.
        const others = list.length > 1 ? list.filter(e => e !== last) : list
        const e = last = others[Math.floor(Math.random() * others.length)]
        turn = { rank: rank, effect: e }
        e.volume = level
        e.play()
    }
    readonly property var lesser: ["move", "move-shelf", "edge", "wrap", "slider", "confirm", "back"]
    property var turn: null     // what has played since the last press or event
    function endTurn() { turn = null }
    // Called as a direction is pressed on a view that moves itself (a grid):
    // sounds the step it then takes, or the edge. A selection that moves for
    // another reason (new games, a filter) stays silent.
    function step(view, event, list) {   // list: a plain one, up and down only
        if (!(list ? [] : [Qt.Key_Left, Qt.Key_Right]).concat([Qt.Key_Up, Qt.Key_Down]).includes(event.key)) return
        const from = view.currentIndex, held = event.isAutoRepeat
        Qt.callLater(() => {
            if (!view || !view.activeFocus) return
            const by = Math.abs(view.currentIndex - from)
            if (by) play(by > 1 ? "move-shelf" : "move")
            else if (!held) play("edge")
        })
    }
    // How long a sound needs before the console goes quiet: 0 when it won't be
    // heard (off, silent, no file, a file that did not load).
    function lead(id, ms) {
        return enabled && level > 0 && !Gamescope.gameInFront
               && (effects[id] || []).some(e => e.status === SoundEffect.Ready) ? ms : 0
    }
    // Only boot-wait goes on until it is stopped.
    function stop(id) { for (const e of effects[id] || []) e.stop() }
}

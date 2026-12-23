pragma Singleton
import QtQuick
import QtCore
import QtMultimedia
import Mudos

// The console's own sounds (docs/ui-sounds.md). A theme carries
// sounds/<id>.wav, or <id>-1.wav, -2, -3 to vary a repeated one; the base
// theme has the defaults. An id with no file plays nothing, so sounds can
// arrive one at a time. Motion.cue() plays a beat's sound; anything else
// calls play(id). All are loaded up front, so the first press is not late.
QtObject {
    id: sounds

    property Settings store: Settings {
        category: "appearance"
        property bool sounds: true
        property real soundLevel: 0.6
    }
    property bool enabled: store.sounds
    onEnabledChanged: store.sounds = enabled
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
    // id (and id-short) -> the SoundEffects to choose from
    property var effects: ({})
    property Component maker: Component { SoundEffect {} }
    function load() {
        for (const k in effects) for (const e of effects[k]) e.destroy()
        const out = {}
        for (const id of ids) {
            for (const name of [id, id + "-short"]) {
                const list = []
                for (const v of [name, name + "-1", name + "-2", name + "-3"]) {
                    const url = Themes.assetOrBase("sounds/" + v + ".wav")
                    if (url.toString() !== "") list.push(maker.createObject(sounds, { source: url }))
                }
                if (list.length) out[name] = list
            }
        }
        effects = out
    }
    property Connections watch: Connections {
        target: Themes
        function onChanged() { sounds.load() }
    }
    Component.onCompleted: load()

    // `short`: the shorter version, when there is one (reduced motion, or the
    // same event again in quick succession).
    function play(id, short) {
        if (!enabled || level <= 0) return
        if (Gamescope.gameInFront && !overGame.includes(id)) return
        const list = ((short || Motion.reduced) && effects[id + "-short"]) || effects[id]
        if (!list || !list.length) return
        const e = list[Math.floor(Math.random() * list.length)]
        e.volume = level
        e.play()
    }
}

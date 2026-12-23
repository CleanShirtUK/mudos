pragma Singleton
import QtQuick
import QtCore
import Mudos

// The conductor: one clock for the console's choreography
// (docs/liquid-motion-plan.md). Something that changes the whole screen (a
// space, a regroup, a page, a launch) calls cue(); everything that moves with
// it reads the same beat, so cards land in order along one front and the
// backdrop's crest passes under them at the same speed.
//
// A theme opts in with motion.choreography "full" (Liquid). With "none"
// (Blades and the base), or Reduced motion chosen in Appearance, nothing is
// staggered and the backdrop does not answer: fades stay, so nothing snaps.
QtObject {
    id: motion

    // ---- the player's choice (System › Appearance) ------------------------------
    property Settings store: Settings {
        category: "appearance"
        property bool reducedMotion: false
    }
    property bool reduced: store.reducedMotion
    onReducedChanged: store.reducedMotion = reduced
    readonly property bool full: Theme.choreography === "full" && !reduced

    // ---- time --------------------------------------------------------------------
    // 1 is real time; development builds slow it down (F9) to look at a beat
    // frame by frame. Everything new goes through ms() and spring().
    property real timeScale: 1
    function ms(x) { return Math.round(x / Math.max(0.02, timeScale)) }
    function spring(k) { return k * timeScale * timeScale }
    function damping(d) { return d * timeScale }
    readonly property var springs: Theme.springs
    // How long a front takes to cross the whole screen.
    readonly property int sweep: ms(Theme.stagger * 10)

    // ---- beats ---------------------------------------------------------------------
    // kind: boot | space | regroup | enter | leave | select | launch | install | dialog
    // info: { direction: "right" | "left" | "up" | "down" | "diagonal" | "out",
    //         origin: Qt.point (window pixels, for "out"), sound: false to stay quiet }
    property int generation: 0
    property string beat: ""
    property var beatInfo: ({})
    property real beatAt: 0
    signal cued(string kind, var info)
    function cue(kind, info) {
        beat = kind
        beatInfo = info || {}
        beatAt = Date.now()
        generation++
        if (full) wavesKick(kind, beatInfo)
        cued(kind, beatInfo)
        if (beatInfo.sound !== false) {
            const id = kind === "space" ? (beatInfo.direction === "left" ? "space-left" : "space-right")
                     : kind === "enter" ? "page-open" : kind === "leave" ? "page-close"
                     : kind === "dialog" ? "dialog-open" : kind
            Sounds.play(id)
        }
    }
    // ---- the boot -------------------------------------------------------------------
    // While the splash waits (Liquid), home stays hidden behind it and the
    // ribbons draw in as the stores settle; then cue("boot") plays the finale.
    // Any button during it settles everything at once (settle()).
    property bool booting: false
    signal settled()
    function settle() { if (beat === "boot" && sinceBeat() < 3000) settled() }

    // How long ago the last beat started, ms (for things made during it).
    function sinceBeat() { return Date.now() - beatAt }
    // Whether a thing just made belongs to the beat still sweeping across.
    function inBeat() { return full && beatAt > 0 && sinceBeat() < sweep + ms(220) }

    // Where `item` is along the beat's front, as a delay in ms: things the
    // front reaches later start later. By place on screen, not by index, so
    // rows, grids and shelves all ripple the same way.
    function delayFor(item) {
        if (!full || !item || !item.Window.window) return 0
        const w = item.Window.window
        const p = item.mapToItem(null, item.width / 2, item.height / 2)
        const fx = Math.max(0, Math.min(1, p.x / Math.max(1, w.width)))
        const fy = Math.max(0, Math.min(1, p.y / Math.max(1, w.height)))
        const d = beatInfo.direction || "right"
        let f = fx
        if (d === "left") f = 1 - fx
        else if (d === "down") f = fy
        else if (d === "up") f = 1 - fy
        else if (d === "diagonal") f = fx * 0.65 + fy * 0.35
        else if (d === "out") {
            const o = beatInfo.origin || Qt.point(w.width / 2, w.height / 2)
            f = Math.min(1, Math.hypot(p.x - o.x, p.y - o.y) / Math.hypot(w.width, w.height) * 1.6)
        }
        return Math.round(f * sweep)
    }

    // ---- the backdrop's answer (LiquidBackdrop reads these) ------------------------
    // Each is a target: the backdrop eases towards it on its own springs.
    readonly property real react: full ? (Theme.waves.react || 0) : 0
    readonly property real follow: full ? (Theme.waves.follow || 0) : 0
    // Sideways drift of the ribbons, in radians of their phase (accumulates).
    property real flow: 0
    // Vertical offset of the ribbon field, a fraction of the screen.
    property real swell: 0
    // A crest sweeping across: when it started and which way.
    property real frontAt: 0
    property string frontDirection: "right"
    // Energy: each beat sets a kick; the backdrop decays it.
    property real surge: 0
    property int surgeCount: 0
    // The point the ribbons lean towards (window fractions), and how much.
    property point focus: Qt.point(0.5, 0.6)
    property real focusPull: 0
    // Per-space hue rotation (turns), set by the home layout.
    property real hue: 0
    // A dialog pouring open (Pour): lenses in it sit still on their row
    // until it has its shape.
    property bool pouring: false
    // Which way the hero art changes over (1: the selection went right).
    property int heroDirection: 1
    // The ribbons drawn in from the left, 0..1 (the boot; 1 the rest of the time).
    property real reveal: 1
    // At boot the crest goes when the cards do (Choreo.bootDelay).
    property Timer bootCrest: Timer {
        interval: motion.ms(900)
        onTriggered: { motion.frontDirection = "right"; motion.frontAt = Date.now() }
    }
    function kick(amount) { surge = amount; surgeCount++ }
    function wavesKick(kind, info) {
        const dir = info.direction || "right"
        if (kind === "space") flow += (dir === "left" ? -1 : 1) * 0.9 * follow
        if (kind === "boot") bootCrest.restart()
        else if (["space", "regroup", "enter", "launch"].includes(kind)) {
            frontAt = Date.now()
            frontDirection = dir
        }
        const amounts = { boot: 1.0, launch: 1.0, space: 0.45, regroup: 0.5, enter: 0.3, leave: 0.2,
                          install: 0.6, dialog: 0.15, select: 0.08, stir: 0.3 }
        kick((amounts[kind] || 0.1) * react)
    }
    // A sideways step along a row: the ribbons drift with it, a little.
    function nudge(direction) {
        if (!full) return
        flow += (direction < 0 ? -1 : 1) * 0.12 * follow
    }
    // The selection's place on screen, for the ribbons to lean towards.
    function lookAt(item) {
        if (!full || !item || !item.Window.window) return
        const w = item.Window.window
        const p = item.mapToItem(null, item.width / 2, item.height / 2)
        focus = Qt.point(p.x / Math.max(1, w.width), p.y / Math.max(1, w.height))
    }

    // ---- the selection's lens, handed from one list to the next --------------------
    // FlowLens keeps its rect here (window pixels) while it is the one with
    // focus; a lens that takes focus starts from it and flows to its own row.
    property rect lensRect: Qt.rect(0, 0, 0, 0)
    property real lensAt: 0
    // Set while the focus moves to another space (LiquidHome): a lens there
    // rides in with its space instead of taking over from this one's.
    property bool lensCut: false
    // The card the lens is on (CardLens): a page it opens grows out of it.
    property Item chosenCard: null
}

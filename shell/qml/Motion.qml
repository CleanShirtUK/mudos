pragma Singleton
import QtQuick
import QtCore
import Mudos

// The conductor: one clock and one curve for everything that moves
// (docs/themes/README.md, "Motion"). Something that changes the whole screen
// (a space, a regroup, a page, a launch) calls cue(); what comes in with it
// reads the same beat (Choreo), and the backdrop may answer the big ones.
// Moving the selection is not a beat: nothing but the selection moves.
//
// A theme opts in with motion.choreography "full" (Liquid). With "none" (the
// rest), or Reduced motion chosen in Appearance, nothing enters and the
// backdrop does not answer: fades stay, so nothing snaps.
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
    // frame by frame. Everything new goes through ms().
    property real timeScale: 1
    function ms(x) { return Math.round(x / Math.max(0.02, timeScale)) }
    // The one curve: off at once, slowing decisively, never past the end.
    readonly property int curve: Easing.OutCubic
    // The selection moving (a scale, a lens, a panel's size): at once with
    // Reduced motion.
    readonly property int moveTime: reduced ? 0 : ms(Theme.fast)
    // Something coming in or going (a page's cards, a dialog, a toast).
    readonly property int settleTime: reduced ? 0 : ms(150)

    // ---- beats ---------------------------------------------------------------------
    // kind: boot | space | regroup | enter | leave | launch | install | dialog | stir
    // info: { direction: "right" | "left" (space), sound: false to stay quiet }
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
    // Home's spaces have each been drawn once behind the boot screen
    // (LiquidHome's warming): the boot screen waits for it, a little.
    property bool warmed: true
    signal settled()
    function settle() { if (beat === "boot" && sinceBeat() < 3000) settled() }

    // How long ago the last beat started, ms (for things made during it).
    function sinceBeat() { return Date.now() - beatAt }
    // Whether a thing just made still belongs to the beat.
    function inBeat() { return full && beatAt > 0 && sinceBeat() < settleTime + ms(60) }

    // ---- the backdrop's answer (LiquidBackdrop reads these) ------------------------
    // Each is a target: the backdrop eases towards it.
    readonly property real react: full ? (Theme.waves.react || 0) : 0
    readonly property real follow: full ? (Theme.waves.follow || 0) : 0
    // Sideways drift of the ribbons, in radians of their phase (accumulates).
    property real flow: 0
    // A crest sweeping across (the boot, a launch): when it started.
    property real frontAt: 0
    // Energy: each beat sets a kick; the backdrop decays it.
    property real surge: 0
    property int surgeCount: 0
    // Per-space hue rotation (turns), set by the home layout.
    property real hue: 0
    // The ribbons drawn in from the left, 0..1 (the boot; 1 the rest of the time).
    property real reveal: 1
    function kick(amount) { surge = amount; surgeCount++ }
    function wavesKick(kind, info) {
        if (kind === "space") flow += (info.direction === "left" ? -1 : 1) * 0.25 * follow
        else if (kind === "boot" || kind === "launch") frontAt = Date.now()
        // The big moments only; opening a page or a dialog stirs nothing.
        const amounts = { boot: 1.0, launch: 1.0, install: 0.6, stir: 0.3 }
        if (amounts[kind]) kick(amounts[kind] * react)
    }

    // The focused card lens is still on its way (CardLens): a card it has
    // just left keeps its own bezel hidden until it has gone (CardGlass).
    property bool lensMoving: false

    // ---- the lines' light and pace ------------------------------------------------
    // How bright the backdrop's lines are (0 dark .. 1) and how fast they run
    // (a multiple of their own speed). Shaped as orbit-wallpaper-engine's
    // login and logout (CleanShirtUK/orbit-wallpaper-engine, renderer.c):
    //  - dark: static and black, as the splash before it (the boot screen);
    //  - intro (the finish of boot, 4.5 s): light up over the first 22%; the
    //    speed from nearly still to 34x by 5%, held to 8%, then decaying
    //    (e^-10) back to 1;
    //  - out (a page with art opens, 0.3 s): light falls to 0 while the speed
    //    eases to 15%, then stops;
    //  - in (back from it, 0.3 s): out reversed.
    property real lineLight: 1
    property real linePace: 1
    property real lineAt: 1
    property string lineCurve: ""
    property real lineFrom: 1
    property NumberAnimation lineRun: NumberAnimation {
        target: motion; property: "lineAt"; from: 0; to: 1
        onStopped: motion.lineSettle()
    }
    onLineAtChanged: if (lineRun.running) lineShape(lineAt)
    function smooth(p) { return p * p * (3 - 2 * p) }
    function lineShape(p) {
        if (lineCurve === "intro") {
            lineLight = Math.min(1, p / 0.22)
            if (p < 0.05) linePace = 0.01 + (34 - 0.01) * smooth(p / 0.05)
            else if (p < 0.08) linePace = 34
            else {
                const d = Math.exp(-10 * (p - 0.08) / 0.92), end = Math.exp(-10)
                linePace = 1 + 33 * (d - end) / (1 - end)
            }
        } else if (lineCurve === "out") {
            lineLight = lineFrom * (1 - p)
            linePace = 1 - 0.85 * smooth(p)
        } else if (lineCurve === "in") {
            lineLight = lineFrom + (1 - lineFrom) * p
            linePace = 0.15 + 0.85 * smooth(p)
        }
    }
    function lineSettle() {
        if (lineCurve === "out") { lineLight = 0; linePace = 0 }
        else if (lineCurve !== "") { lineLight = 1; linePace = 1 }
        lineCurve = ""
    }
    function lines(curve) {
        lineRun.stop()
        if (curve === "dark") { lineCurve = ""; lineLight = 0; linePace = 0; return }
        lineCurve = curve
        lineFrom = lineLight
        if (!full) { lineSettle(); return }
        lineRun.duration = ms(curve === "intro" ? 4500 : 300)
        lineRun.start()
    }
}

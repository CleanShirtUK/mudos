import QtQuick
import Mudos

// A settings page on teletext: the header row with a page number, the page's
// name double height on a blue band, the choices along the foot in the
// controller's colours. The page itself is drawn in chunky pixels (the
// theme's "pixelate").
Item {
    id: frame
    property var page
    readonly property rect area: Qt.rect(Theme.margin, 230, width - 2 * Theme.margin, height - 230 - 150)
    property date now: new Date()
    Timer { interval: 1000; running: frame.visible; repeat: true; onTriggered: frame.now = new Date() }
    readonly property int num: 700 + Math.abs(String(page ? page.title : "").split("").reduce((a, c) => a * 31 + c.charCodeAt(0), 7)) % 99

    // The bottom row's labels, packed into 39 columns: bare bumper hints are
    // left out, long labels lose words from the end (never cut mid-word), and
    // when that is not enough the hints past A and B go.
    readonly property var fastext: {
        let hints = (frame.page ? frame.page.shownHints : []).filter(h => h.text)
        const room = 39, gap = 2
        const total = list => list.reduce((n, h) => n + h.text.length, 0) + gap * Math.max(0, list.length - 1)
        hints = hints.map(h => ({ button: h.button, text: h.text }))
        while (total(hints) > room) {
            const longest = hints.reduce((a, h) => h.text.length > a.text.length ? h : a, hints[0])
            const words = longest.text.split(" ")
            if (words.length > 1 && longest.text.length > 8) { longest.text = words.slice(0, -1).join(" ").replace(/[\s:\/·,-]+$/, ""); continue }
            const spare = hints.findIndex(h => h.button !== "a" && h.button !== "b")
            if (spare < 0) { longest.text = longest.text.slice(0, 8); continue }
            hints.splice(spare, 1)
        }
        let col = 1
        return hints.map(h => { const out = { button: h.button, text: h.text, col: col }; col += h.text.length + gap; return out })
    }
    TeletextScreen {
        TT { col: 1; row: 0; text: "P" + frame.num }
        TT { col: 7; row: 0; text: "MUDOS"; fg: "#ffff00" }
        TT { col: 14; row: 0; text: String(frame.num) }
        TT { col: 19; row: 0; text: Qt.formatDate(frame.now, "ddd dd MMM") }
        TTNetwork {}
        TT { col: 38; row: 0; text: Qt.formatTime(frame.now, "hh:mm") + "/" + Qt.formatTime(frame.now, "ss"); fg: "#ffff00" }
        Rectangle { y: 20; width: 480; height: 80; color: "#0000ff" }
        TT { col: 2; row: 2; big: true; fg: "#ffff00"; text: frame.page ? frame.page.title.toUpperCase().slice(0, 40) : "" }
        Repeater {
            model: frame.fastext
            TT {
                required property var modelData
                col: modelData.col; row: 24
                text: modelData.text
                fg: ({ a: "#00ff00", b: "#ff0000", x: "#00ffff", y: "#ffff00" })[modelData.button] || "#ffffff"
            }
        }
    }
}

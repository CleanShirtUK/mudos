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

    TeletextScreen {
        TT { col: 1; row: 0; text: "P" + frame.num }
        TT { col: 7; row: 0; text: "MUDOS"; fg: "#ffff00" }
        TT { col: 14; row: 0; text: String(frame.num) }
        TT { col: 19; row: 0; text: Qt.formatDate(frame.now, "ddd dd MMM") }
        TT { col: 38; row: 0; text: Qt.formatTime(frame.now, "hh:mm") + "/" + Qt.formatTime(frame.now, "ss"); fg: "#ffff00" }
        Rectangle { y: 20; width: 480; height: 80; color: "#0000ff" }
        TT { col: 2; row: 2; big: true; fg: "#ffff00"; text: frame.page ? frame.page.title.toUpperCase().slice(0, 40) : "" }
        Repeater {
            model: (frame.page ? frame.page.hints : []).slice(0, 4)
            TT {
                required property var modelData
                required property int index
                col: 1 + index * 12; row: 24
                text: modelData.text.slice(0, 11)
                fg: ({ a: "#00ff00", b: "#ff0000", x: "#00ffff", y: "#ffff00" })[modelData.button] || "#ffffff"
            }
        }
    }
}

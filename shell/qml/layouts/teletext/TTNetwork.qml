import QtQuick
import Mudos

// The connection in the header row, between the date and the time: seven
// cells, in words and block graphics.
Item {
    id: net
    readonly property string link: (Ui.network && Ui.network.state) || "unknown"
    readonly property bool wifi: link === "wifi"
    readonly property int bars: { const s = (Ui.network && Ui.network.signal) || 0; return s >= 67 ? 3 : s >= 34 ? 2 : 1 }
    visible: link !== "unknown"
    TT {
        col: 30; row: 0
        text: (net.wifi ? qsTr("WIFI") : net.link === "wired" ? qsTr("WIRED") : net.link === "connecting" ? qsTr("JOINING")
               : net.link === "limited" ? qsTr("NO WEB") : qsTr("OFFLINE")).slice(0, net.wifi ? 4 : 7)
        fg: net.link === "limited" ? "#ffff00" : net.link === "off" || net.link === "offline" ? "#ff0000" : "#00ffff"
        flash: net.link === "connecting"
    }
    Repeater {
        model: net.wifi ? 3 : 0
        Rectangle {
            required property int index
            x: 342 + index * 8; width: 6
            height: 6 + index * 4; y: 17 - height
            color: index < net.bars ? "#00ffff" : "#0000ff"
        }
    }
}

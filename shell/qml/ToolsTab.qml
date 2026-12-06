import QtQuick
import Mudos

// Applications and utilities that are not games: each a tile that opens its
// own page. Add a tool by adding an entry to `tools`.
FocusScope {
    id: tab
    property var shell
    property var frameGen: ({})

    function refresh() { Backend.call("framegen.status", {}, (r, err) => { if (!err) tab.frameGen = r }) }
    onActiveFocusChanged: if (activeFocus) refresh()

    readonly property var tools: [
        { name: "Frame generation", by: "Lossless Scaling",
          about: "Smoother motion: extra frames between the ones a game draws.",
          status: !frameGen.settings ? "" : frameGen.reason ? "Needs setting up"
                : frameGen.settings.enabled ? "On for every game · " + frameGen.settings.multiplier + "×"
                : "Off unless a game turns it on",
          page: "FrameGenPage.qml" },
        { name: "Files from your phone", by: "Inbox",
          about: "Send ROMs, firmware and keys from a phone or laptop on the same network.",
          status: "", page: "CompanionPage.qml" },
        { name: "Downloads", by: "",
          about: "What is installing, queued, or finished.",
          status: (() => { const n = Backend.jobs.filter(j => j.state === "running" || j.state === "queued").length
                           return n ? n + " active" : "Nothing in progress" })(),
          page: "DownloadsPage.qml" },
    ]

    Text {
        x: Theme.margin
        y: 150
        text: "Tools"
        color: Theme.text
        font.family: Theme.displayFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textTitle
        font.weight: Font.DemiBold
    }

    GridView {
        id: grid
        focus: true
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom
                  topMargin: 240; leftMargin: Theme.margin - 12; bottomMargin: 140 }
        cellWidth: 560
        cellHeight: 280
        model: tab.tools
        keyNavigationEnabled: true
        interactive: false
        delegate: Item {
            id: cell
            required property var modelData
            required property int index
            readonly property bool current: GridView.isCurrentItem && grid.activeFocus
            width: grid.cellWidth
            height: grid.cellHeight
            Rectangle {
                id: tile
                anchors { fill: parent; margins: 12 }
                radius: Theme.radius
                color: cell.current ? Theme.surfaceHigh : Theme.surface
                scale: cell.current ? 1.03 : 1.0
                Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
                Column {
                    anchors { fill: parent; margins: 32 }
                    spacing: 10
                    Text {
                        text: cell.modelData.name
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textLarge
                        font.weight: Font.DemiBold
                    }
                    Text {   // kept when empty, so every tile's text lines up
                        text: cell.modelData.by || " "
                        color: Theme.accent
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        font.weight: Font.DemiBold
                    }
                    Text {
                        width: parent.width
                        text: cell.modelData.about
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                }
                Text {
                    anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 32 }
                    text: cell.modelData.status
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
                FocusRing { anchors.fill: parent; visible: cell.current }
            }
        }
        Keys.onPressed: (event) => {
            if (!Buttons.is(event, Buttons.a)) return
            const t = tab.tools[currentIndex]
            if (t) tab.shell.push(Qt.resolvedUrl(t.page), { shell: tab.shell })
            event.accepted = true
        }
    }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Open" }]
    }
}

import QtQuick
import Mudos

// Clock, network, handheld battery (crisp vector gauge), downloads, and connected controllers.
// Uses pure QML vectors + bundled monochrome SVGs (never emoji fonts) so glyphs stay sharp everywhere.
Item {
    id: status
    property color ink: Theme.text
    property bool downloads: true    // off where the bar needs the room
    property alias spacing: row.spacing
    implicitWidth: row.implicitWidth
    implicitHeight: row.implicitHeight
    // On the wallpaper: a soft glow behind it (Halo), never a panel.
    Halo { target: row }
Row {
    id: row
    anchors.right: parent.right
    spacing: 24
    layoutDirection: Qt.RightToLeft

    MinuteClock { id: clock }

    RollText {   // the time rolls over as the minute turns (Liquid)
        anchors.verticalCenter: parent.verticalCenter
        text: Format.time(clock.now)
        color: status.ink
        font.family: Theme.panes ? Theme.headingFont : Theme.font
        font.pixelSize: Theme.textBody
        font.weight: Theme.labelWeight
    }

    NetworkIcon { ink: status.ink; anchors.verticalCenter: parent.verticalCenter }

    BatteryGauge {
        anchors.verticalCenter: parent.verticalCenter
        ink: status.ink
        charge: Theme.bladed ? status.ink : Theme.good
        low: Theme.bladed ? status.ink : Theme.bad
    }

    // Connected controllers (bundled monochrome SVG icon, no emoji tofu)
    Repeater {
        model: Theme.panes ? [] : Gamepad.controllers
        Row {
            required property var modelData
            anchors.verticalCenter: parent.verticalCenter
            spacing: 6
            Image {
                source: "qrc:/qt/qml/Mudos/icons/gamepad.svg"
                sourceSize.width: 24
                sourceSize.height: 24
                width: 24; height: 24
                opacity: 0.85
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                visible: modelData.battery >= 0 && !modelData.wired
                text: modelData.battery + "%"
                color: modelData.battery <= 15 ? Theme.bad : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }

    // Active downloads indicator
    Row {
        readonly property var active: Backend.jobs.filter(j => j.state === "running" || j.state === "queued")
        visible: status.downloads && active.length > 0
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8
        Icon { name: "download"; size: 34; color: status.ink; anchors.verticalCenter: parent.verticalCenter }
        Text {
            readonly property var job: parent.active.find(j => j.state === "running") || parent.active[0]
            text: job ? (job.progress >= 0 ? Math.round(job.progress * 100) + "%" : "…")
                        + (parent.active.length > 1 ? "  +" + (parent.active.length - 1) : "") : ""
            color: status.ink
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            anchors.verticalCenter: parent.verticalCenter
        }
    }
}
}

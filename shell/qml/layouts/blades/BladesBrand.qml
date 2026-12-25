import QtQuick
import Mudos

// The header's right end: a sphere of brushed silver with a ring of light
// round it, the console's name in soft lowercase beside it, and the time.
Row {
    spacing: 18
    Row {
        readonly property var active: Backend.jobs.filter(j =>
            (j.state === "running" || j.state === "queued")
            && (j.kind === "install" || j.kind === "update" || j.kind === "download"
                || j.kind === "runner" || j.kind === "mod" || j.kind === "setup"))
        visible: active.length > 0
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8
        Image {
            source: "qrc:/qt/qml/Mudos/icons/download.svg"
            sourceSize.width: 24
            sourceSize.height: 24
            width: 24; height: 24
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            readonly property var job: parent.active.find(j => j.state === "running") || parent.active[0]
            text: job ? (job.progress >= 0 ? qsTr("%1%").arg(Format.number(Math.round(job.progress * 100))) : "…")
                        + (parent.active.length > 1 ? "  +" + Format.number(parent.active.length - 1) : "") : ""
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    BatteryGauge {
        anchors.verticalCenter: parent.verticalCenter
        ink: "white"; dim: "white"; charge: "white"; low: "white"
    }
    NetworkIcon { anchors.verticalCenter: parent.verticalCenter; ink: "white"; alert: "#ffd27a" }
    BladesClock {
        anchors.verticalCenter: parent.verticalCenter
        color: "white"
        font.weight: Font.Normal
    }
    Item { width: 10; height: 1 }
    Rectangle {
        anchors.verticalCenter: parent.verticalCenter
        width: 58; height: 58; radius: 29
        gradient: Gradient {
            GradientStop { position: 0; color: "#f4f6f7" }
            GradientStop { position: 0.5; color: "#aab3b9" }
            GradientStop { position: 1; color: "#6e787f" }
        }
        border.color: Qt.rgba(0, 0, 0, 0.25)
        Rectangle {
            anchors.centerIn: parent
            width: 38; height: 38; radius: 19
            color: "transparent"
            border.color: Qt.lighter(Theme.accent, 1.4)
            border.width: 5
            opacity: 0.9
        }
        Rectangle {
            x: 12; y: 6; width: 30; height: 16; radius: 8
            color: Qt.rgba(1, 1, 1, 0.55)
        }
    }
    Text {
        anchors.verticalCenter: parent.verticalCenter
        text: "mudos"
        color: Qt.rgba(1, 1, 1, 0.92)
        font.family: Theme.displayFont
        font.pixelSize: 48
        font.weight: Font.DemiBold
        style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.25)
    }
}

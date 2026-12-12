import QtQuick
import Mudos

// Clock, downloads and controller batteries. Shown on Home and in the Guide.
Row {
    id: row
    spacing: 28
    layoutDirection: Qt.RightToLeft

    property date now: new Date()
    Timer {   // align ticks to the minute; one wake-up a minute
        interval: (60 - new Date().getSeconds()) * 1000
        running: true
        repeat: true
        onTriggered: { row.now = new Date(); interval = 60000 }
    }

    Text {
        anchors.verticalCenter: parent.verticalCenter
        text: Qt.formatTime(row.now, Qt.locale().timeFormat(Locale.ShortFormat))
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textBody
        font.weight: Font.DemiBold
    }
    Row {
        readonly property var bat: (Ui.handheldStatus && Ui.handheldStatus.battery) || ({ present: false })
        visible: !!bat.present && bat.percent >= 0
        anchors.verticalCenter: parent.verticalCenter
        spacing: 6
        Text {
            text: parent.bat.charging ? "⚡" : "🔋"
            font.pixelSize: Theme.textSmall
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            text: parent.bat.percent + "%"
                  + (parent.bat.watts > 0 ? " · " + parent.bat.watts.toFixed(0) + "W" : "")
            color: !parent.bat.charging && parent.bat.percent <= 15 ? Theme.bad
                 : parent.bat.charging ? Theme.good : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    Repeater {
        model: Gamepad.controllers
        Row {
            required property var modelData
            anchors.verticalCenter: parent.verticalCenter
            spacing: 8
            Text {
                text: "🎮"
                font.pixelSize: Theme.textBody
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
    Row {
        readonly property var active: Backend.jobs.filter(j => j.state === "running" || j.state === "queued")
        visible: active.length > 0
        anchors.verticalCenter: parent.verticalCenter
        spacing: 10
        Text {
            text: "↓"
            color: Theme.accent
            font.pixelSize: Theme.textBody
            font.bold: true
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            readonly property var job: parent.active.find(j => j.state === "running") || parent.active[0]
            text: job ? (job.progress >= 0 ? Math.round(job.progress * 100) + "%" : "…")
                        + (parent.active.length > 1 ? "  +" + (parent.active.length - 1) : "") : ""
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            anchors.verticalCenter: parent.verticalCenter
        }
    }
}

import QtQuick
import QtQuick.Shapes
import Mudos

// The volume, briefly, when the volume or mute keys change it (a handheld's
// own buttons): a speaker, a bar and the level, at the top of the screen.
// Never takes focus; fades a moment after the last press.
Item {
    id: root
    property int level: 0
    property bool muted: false
    function show(newLevel, isMuted) {
        level = Math.max(0, Math.min(100, newLevel))
        muted = isMuted
        shown = true
        hide.restart()
    }
    property bool shown: false
    Timer { id: hide; interval: 1600; onTriggered: root.shown = false }

    Rectangle {
        id: pill
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 48 }
        width: 560
        height: 96
        radius: height / 2
        color: Qt.rgba(0.06, 0.07, 0.09, 0.88)
        border.color: Qt.rgba(1, 1, 1, 0.18)
        border.width: 1
        opacity: root.shown ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: root.shown ? 90 : 320 } }

        // A speaker, with waves for the level (or a cross when muted).
        Shape {
            id: speaker
            x: 36
            anchors.verticalCenter: parent.verticalCenter
            width: 52; height: 44
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: "white"; strokeWidth: 3; fillColor: "white"
                joinStyle: ShapePath.RoundJoin
                PathSvg { path: "M 2 15 L 12 15 L 24 4 L 24 40 L 12 29 L 2 29 Z" }
            }
            ShapePath {
                strokeColor: root.muted || root.level === 0 ? "transparent" : "white"
                strokeWidth: 3.5; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                PathSvg { path: "M 31 14 Q 36 22 31 30" }
            }
            ShapePath {
                strokeColor: root.muted || root.level < 50 ? "transparent" : "white"
                strokeWidth: 3.5; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                PathSvg { path: "M 38 8 Q 47 22 38 36" }
            }
            ShapePath {
                strokeColor: root.muted ? "white" : "transparent"
                strokeWidth: 3.5; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                PathSvg { path: "M 32 15 L 46 29 M 46 15 L 32 29" }
            }
        }
        Rectangle {   // the bar
            id: track
            anchors { left: speaker.right; leftMargin: 26; right: value.left; rightMargin: 22; verticalCenter: parent.verticalCenter }
            height: 12
            radius: height / 2
            color: Qt.rgba(1, 1, 1, 0.18)
            Rectangle {
                width: parent.width * (root.muted ? 0 : root.level / 100)
                height: parent.height
                radius: parent.radius
                color: Theme.accent
                Behavior on width { NumberAnimation { duration: 90 } }
            }
        }
        Text {
            id: value
            anchors { right: parent.right; rightMargin: 36; verticalCenter: parent.verticalCenter }
            width: 120
            horizontalAlignment: Text.AlignRight
            text: root.muted ? qsTr("Muted") : Format.number(root.level) + "%"
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            font.weight: Font.DemiBold
        }
    }
}

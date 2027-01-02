import QtQuick
import QtQuick.Shapes
import Mudos

// The console's own battery (a handheld), all in the one icon: filled as far
// as it is full, with the percentage in it, and a bolt while the charger is
// connected. Green only while it is really charging, red when it is low.
// Nothing on a console without one.
Item {
    id: gauge
    property color ink: Theme.text
    property color low: Theme.bad
    property color charge: Theme.good
    readonly property var bat: (Ui.handheldStatus && Ui.handheldStatus.battery) || ({ present: false })
    readonly property bool plugged: !!bat.plugged || !!bat.charging
    readonly property bool isLow: !plugged && bat.percent <= 15
    readonly property color tone: isLow ? low : bat.charging ? charge : ink
    readonly property real level: Math.max(0, Math.min(100, bat.percent || 0)) / 100
    visible: !!bat.present && bat.percent >= 0
    implicitWidth: body.width + 5
    implicitHeight: body.height

    component Words: Item {     // once over what is full, once over what is not
        id: words
        property color color: "black"
        width: body.width; height: body.height
        Row {
            anchors.centerIn: parent
            spacing: 2
            Text {
                text: Format.number(Math.round(gauge.bat.percent || 0))
                color: words.color
                font.family: Theme.font
                font.pixelSize: 21
                font.weight: Font.Bold
                anchors.verticalCenter: parent.verticalCenter
            }
            Shape {
                visible: gauge.plugged
                width: 11; height: 18
                anchors.verticalCenter: parent.verticalCenter
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeColor: "transparent"
                    fillColor: words.color
                    PathSvg { path: "M 6.9 0 L 0 10.3 L 4.6 10.3 L 3.5 18 L 11 6.8 L 6 6.8 Z" }
                }
            }
        }
    }
    Rectangle {
        id: body
        width: 54; height: 28
        radius: Theme.corner(8)
        color: Theme.fade(gauge.tone, 0.3)
        Words { color: gauge.ink }
        Item {
            clip: true
            width: Math.round(parent.width * gauge.level); height: parent.height
            Rectangle { width: body.width; height: body.height; radius: body.radius; color: gauge.tone }
            Words { color: Theme.on(gauge.tone) }
        }
    }
    Rectangle { x: body.width + 2; anchors.verticalCenter: body.verticalCenter; width: 3; height: 10; radius: Theme.corner(1.5); color: Theme.fade(gauge.tone, gauge.level > 0.99 ? 1 : 0.5) }
}

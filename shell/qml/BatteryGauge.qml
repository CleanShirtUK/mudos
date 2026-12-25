import QtQuick
import QtQuick.Shapes
import Mudos

// The console's own battery (a handheld): how full, a bolt while the charger
// is connected (charging, full or held short of it), green only while it is
// really charging. Nothing on a console without one.
Row {
    id: gauge
    property color ink: Theme.text
    property color dim: Theme.textDim
    property color low: Theme.bad
    property color charge: Theme.good
    readonly property var bat: (Ui.handheldStatus && Ui.handheldStatus.battery) || ({ present: false })
    readonly property bool plugged: !!bat.plugged || !!bat.charging
    readonly property bool isLow: !plugged && bat.percent <= 15
    readonly property color tone: isLow ? low : bat.charging ? charge : dim
    visible: !!bat.present && bat.percent >= 0
    spacing: 8

    Shape {   // the charger is connected
        visible: gauge.plugged
        width: 12; height: 20
        anchors.verticalCenter: parent.verticalCenter
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: "transparent"
            fillColor: gauge.bat.charging ? gauge.charge : gauge.ink
            PathSvg { path: "M 7.5 0 L 0 11.5 L 5 11.5 L 3.8 20 L 12 7.6 L 6.6 7.6 Z" }
        }
    }
    Item {
        width: 34; height: 18
        anchors.verticalCenter: parent.verticalCenter
        Rectangle {
            x: 0; y: 1; width: 30; height: 16; radius: 4
            color: "transparent"
            border.color: gauge.tone
            border.width: 2
            Rectangle {
                x: 3; y: 3
                width: Math.max(2, Math.round(24 * Math.max(0, Math.min(100, gauge.bat.percent || 0)) / 100))
                height: 10; radius: 2
                color: gauge.isLow ? gauge.low : gauge.bat.charging ? gauge.charge : gauge.ink
            }
        }
        Rectangle { x: 31; y: 5; width: 3; height: 8; radius: 1.5; color: gauge.tone }   // its terminal
    }
    Text {
        text: qsTr("%1%").arg(Format.number(gauge.bat.percent || 0))
        color: gauge.tone
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        font.weight: Font.DemiBold
        anchors.verticalCenter: parent.verticalCenter
    }
}

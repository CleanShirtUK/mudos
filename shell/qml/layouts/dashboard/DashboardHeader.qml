import QtQuick
import Mudos

// Across the top of a space or page: a silver bar running in from the left
// edge, ending in a capsule with the name in it; status on the right.
Item {
    id: header
    property string title: ""
    width: parent ? parent.width : 1920
    height: 150

    Rectangle {   // the bar
        x: -40; y: 70
        width: 560; height: 34
        radius: 17
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#e7ecf1" }
            GradientStop { position: 0.5; color: "#7d8996" }
            GradientStop { position: 1.0; color: "#c3cbd3" }
        }
    }
    DashboardPod {
        x: Theme.margin - 20; y: 42
        width: Math.max(420, label.implicitWidth + 120)
        text: header.title
        chosen: true
        scale: 1
        Text { id: label; visible: false; text: header.title; font.pixelSize: Theme.textLarge; font.family: Theme.displayFont
               font.letterSpacing: Theme.displaySpacing; font.capitalization: Theme.displayCaps; font.weight: Font.Bold }
    }
    StatusRow { anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 70 } }
}

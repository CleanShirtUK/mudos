import QtQuick
import Mudos

// A QR code on its white box, sharp at any size: where a hard-edged page has
// one beside its words.
Rectangle {
    property string link: ""
    width: 332
    height: 332
    color: "white"
    Image {
        anchors { fill: parent; margins: 16 }
        source: parent.link ? "image://qr/" + encodeURIComponent(parent.link) : ""
        sourceSize: Qt.size(600, 600)
        smooth: false
    }
}

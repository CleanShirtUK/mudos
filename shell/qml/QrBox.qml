import QtQuick
import Mudos

// A QR code on its white box, sharp at any size: where a hard-edged page has
// one beside its words.
Rectangle {
    property string link: ""
    width: 332
    height: 332
    // Where a notice would come down over it (the top right of a page), none
    // does: how far its left edge is from the right of the screen.
    property real reach: 0
    Binding { target: Ui; property: "cornerTaken"; value: reach; when: visible && link !== "" && reach > 0 }
    color: "white"
    Image {
        anchors { fill: parent; margins: 16 }
        source: parent.link ? "image://qr/" + encodeURIComponent(parent.link) : ""
        sourceSize: Qt.size(600, 600)
        smooth: false
    }
}

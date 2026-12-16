import QtQuick

Item {
    id: band
    property bool footer: false
    clip: true

    Rectangle {
        width: parent.width
        height: parent.height + 50
        y: band.footer ? 0 : -50
        radius: 44
        gradient: Gradient {
            GradientStop { position: 0; color: band.footer ? "#523e4448" : "#8c2e3338" }
            GradientStop { position: 0.65; color: "#69383d42" }
            GradientStop { position: 1; color: band.footer ? "#9e23262b" : "#4d4d5257" }
        }
    }
    Rectangle {
        anchors { left: parent.left; right: parent.right; rightMargin: 40
                  top: band.footer ? parent.top : undefined; bottom: band.footer ? undefined : parent.bottom }
        height: 2
        color: "#88ffffff"
    }
}

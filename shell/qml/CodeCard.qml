import QtQuick
import Mudos

// Something to scan with the phone, in the middle of a page: what it is, a
// line about it, the code, and what to do with it.
Item {
    id: card
    property string title: ""
    property string about: ""
    property string url: ""
    property string message: ""
    property int codeSize: 380
    anchors.centerIn: parent
    width: Math.min(1000, parent ? parent.width - 2 * Theme.inset : 1000)
    height: body.height
    Backing { quiet: true; target: body; padding: Theme.inset }
    component Line: Text {
        width: parent.width
        visible: text !== ""
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        wrapMode: Text.WordWrap
        horizontalAlignment: Text.AlignHCenter
    }
    Column {
        id: body
        width: parent.width
        spacing: 24
        Line {
            text: card.title
            font.family: Theme.headingFont
            font.pixelSize: Theme.textLarge
            font.weight: Theme.headingWeight
        }
        Line { text: card.about; color: Theme.textDim }
        Rectangle {   // scanners need white around the code
            anchors.horizontalCenter: parent.horizontalCenter
            width: card.codeSize
            height: width
            radius: Theme.radius
            color: "white"
            Image {
                anchors { fill: parent; margins: 24 }
                source: card.url ? "image://qr/" + encodeURIComponent(card.url) : ""
                smooth: false
                fillMode: Image.PreserveAspectFit
            }
        }
        Line { text: card.message }
    }
}

import QtQuick
import Mudos

// A message where content would be: loading, failed, nothing to show. Its
// own panel behind it where the layout leaves the wallpaper bare
// (docs/themes/README.md, "Nothing on the bare wallpaper"). Size it by its content:
// place it (anchors.centerIn, say), don't stretch it.
Item {
    id: notice
    property string text: ""
    property string detail: ""        // a second, dimmer line
    property bool busy: false         // the loading dots above
    property color color: Theme.textDim
    property real textSize: Theme.textBody
    property bool emphasis: false     // the first line larger and bright
    property real maxWidth: 1000
    implicitWidth: body.width
    implicitHeight: body.height
    width: implicitWidth
    height: implicitHeight

    Backing { target: body; padding: 32; quiet: true }
    Column {
        id: body
        spacing: 20
        width: Math.min(notice.maxWidth, Math.max(dots.visible ? dots.implicitWidth : 0,
                        first.visible ? first.implicitWidth : 0, second.visible ? second.implicitWidth : 0))
        BusyDots {
            id: dots
            anchors.horizontalCenter: parent.horizontalCenter
            visible: notice.busy && notice.visible
        }
        Text {
            id: first
            width: Math.min(implicitWidth, notice.maxWidth)
            anchors.horizontalCenter: parent.horizontalCenter
            visible: notice.text !== ""
            text: notice.text
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: notice.emphasis ? Theme.text : notice.color
            font.family: Theme.font
            font.pixelSize: notice.emphasis ? Theme.textLarge : notice.textSize
        }
        Text {
            id: second
            width: Math.min(implicitWidth, notice.maxWidth)
            anchors.horizontalCenter: parent.horizontalCenter
            visible: notice.detail !== ""
            text: notice.detail
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }
}

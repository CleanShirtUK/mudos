import QtQuick
import Mudos

// Frame for every settings page: title, B to go back, a hint bar.
FocusScope {
    id: page
    property var shell
    property string title: ""
    property var hints: [{ button: "b", text: "Back" }]
    default property alias content: body.data

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.pop(); event.accepted = true }
    }

    Backdrop { anchors.fill: parent }
    Text {
        id: heading
        x: Theme.margin
        y: 96
        text: page.title
        color: Theme.text
        font.family: Theme.displayFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textTitle
        font.weight: Font.DemiBold
    }
    StatusRow { anchors { right: parent.right; rightMargin: Theme.margin; verticalCenter: heading.verticalCenter } }
    FocusScope {
        id: body
        focus: true
        anchors { left: parent.left; right: parent.right; top: heading.bottom; bottom: hintBar.top
                  leftMargin: Theme.margin; rightMargin: Theme.margin; topMargin: 48; bottomMargin: 24 }
    }
    HintBar {
        id: hintBar
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: page.hints
    }
}

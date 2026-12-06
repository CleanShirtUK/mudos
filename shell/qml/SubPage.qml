import QtQuick
import Mudos

// Frame for every settings page: title, B to go back, a hint bar, and
// optionally `aside`: a DetailPanel on the right about what is selected
// (lists then use `listWidth`, narrower to make room for it).
FocusScope {
    id: page
    property var shell
    property string title: ""
    property var hints: [{ button: "b", text: "Back" }]
    default property alias content: body.data
    property var aside: null
    readonly property int listWidth: aside ? Theme.hubListWidth : Theme.listWidth
    // The panel's least height: pages match it to their list so the two line up.
    property real asideMinHeight: 0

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
    DetailPanel {
        visible: !!page.aside
        anchors { left: parent.left; leftMargin: Theme.margin + page.listWidth + 48; right: parent.right
                  rightMargin: Theme.margin; top: body.top }
        height: Math.min(body.height, Math.max(implicitHeight, page.asideMinHeight))
        detail: page.aside || {}
    }
    HintBar {
        id: hintBar
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: page.hints
    }
}

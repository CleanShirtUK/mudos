import QtQuick
import Mudos

// The store as a page of its own, for layouts that open it from a list
// (the cross bar, teletext). Elsewhere it is a space: StoreTab.
SubPage {
    id: page
    title: qsTr("Store")
    property bool startSearch: false     // open with the keyboard up
    Component.onCompleted: if (startSearch) view.openKeyboard()
    hints: view.hints.concat(view.searching || view.typing ? [] : [{ button: "b", text: qsTr("Back") }])
    StoreView {
        id: view
        anchors.fill: parent
        focus: true
        shell: page.shell
        sideMargin: 0
        footRoom: 12   // the page's frame draws the hints, outside this area
    }
}

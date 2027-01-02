import QtQuick
import Mudos

SubPage {
    id: page
    title: qsTr("Accounts")
    category: "accounts"
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    aside: accounts.currentPanel

    // Adults-only games in the Store: hidden unless turned on (store.settings).
    property bool hideAdult: true
    function setHideAdult(hide) {
        Busy.run("store-adult", qsTr("Changing…"), "store.setHideAdult", { hide: hide }, r => { if (r) page.hideAdult = r.hideAdult })
    }
    readonly property string adultText: qsTr("Adults-only games in the Store")
    readonly property string adultAbout: qsTr("Games the stores mark as adults only. Games you own are always shown.")
    readonly property var adultRow: ({ key: "adult", text: adultText, busy: Busy.text("store-adult"), value: hideAdult ? qsTr("Hidden") : qsTr("Shown"),
        about: adultAbout, panel: Object.assign({ title: adultText, about: adultAbout }, Ui.onOff(!hideAdult, v => page.setHideAdult(!v))) })
    Component.onCompleted: Backend.call("store.settings", {}, (r, e) => { if (!e && r) page.hideAdult = r.hideAdult })

    AccountsMenu {
        id: accounts
        anchors { left: parent.left; top: parent.top }
        width: page.listWidth
        height: parent.height
        shell: page.shell
        showLaunchers: true
        settings: [page.adultRow]
        dialogParent: page
        focus: true
    }
}

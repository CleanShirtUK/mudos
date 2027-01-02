import QtQuick
import QtQuick.Controls
import Mudos

// The web browser. It opens on a list: type an address or words to search
// for, or choose a bookmark. Menu brings the list back over the page, with
// what can be done to the page on it. B goes back a page, then to the list,
// then out. Opened over a game it is a guide to read while playing: closed
// with the Guide button, it opens again where it was (Main.browserUrl).
SubPage {
    id: page
    objectName: "browserPage"
    zone: "search"
    pane: null
    property string query: ""           // searched for at once
    property var onBackOverride: null   // over a game
    property bool listing: true
    property string failure: ""
    property string typed: ""
    property var bookmarks: []
    readonly property var web: loader.item
    readonly property bool onPage: !!web && loader.start !== ""
    readonly property string address: onPage ? web.front.url.toString() : ""
    readonly property string pageTitle: onPage ? web.front.title || Web.site(address) : ""
    readonly property bool marked: bookmarks.some(b => b.url === address)
    readonly property bool inFront: visible && (!!onBackOverride || StackView.status === StackView.Active)
    readonly property bool watching: onPage && !listing && web.fullScreen     // a film on the whole screen
    title: listing || !pageTitle ? qsTr("Web browser") : pageTitle
    detail: listing ? "" : Web.site(address)
    hints: listing ? [{ button: "a", text: qsTr("Open") }].concat(list.chosen && list.chosen.bookmark ? [{ button: "x", text: qsTr("Remove") }] : [],
                      [{ button: "b", text: page.onBackOverride ? qsTr("Back to game") : qsTr("Back") }])
         : web && web.pointer ? [{ button: "a", text: qsTr("Click") }, { button: "y", text: qsTr("Keyboard") }, { button: "x", text: qsTr("Hide pointer") }, { button: "start", text: qsTr("Menu") }]
         : [{ button: "a", text: qsTr("Select") }, { button: "x", text: qsTr("Pointer") }, { button: "y", text: qsTr("Keyboard") }, { button: "start", text: qsTr("Menu") }, { button: "b", text: qsTr("Back") }]

    Component.onCompleted: {
        Backend.call("web.status", {}, (r, e) => { if (!e && r) page.bookmarks = r.bookmarks || [] })
        if (query) go(Web.address(query))
        else if (shell && shell.browserUrl) go(shell.browserUrl)
    }
    onAddressChanged: if (shell && /^https?:/i.test(address)) shell.browserUrl = address

    function go(url) {
        if (!url) return
        failure = ""
        if (web) web.front.url = url
        else loader.start = url
        show(false)
    }
    function show(menu) {
        listing = menu
        if (menu) { list.currentIndex = 0; list.forceActiveFocus() }
        else if (web) web.forceActiveFocus()
    }
    function leave() {
        if (shell) shell.browserUrl = ""     // closed, not left open behind a game
        if (page.onBackOverride) page.onBackOverride()
        else shell.pop(page)
    }
    onBack: () => {
        if (keyboard.visible) stopTyping()
        else if (listing || !web.goBack()) { if (listing) leave(); else show(true) }
        return true
    }
    function toggleKeyboard() {
        if (!listing) web.toggleKeyboard()
        else if (keyboard.visible) stopTyping()
        else type()
    }
    function type() { typed = ""; keyboard.visible = true; keyboard.forceActiveFocus() }
    function stopTyping() { keyboard.visible = false; list.forceActiveFocus() }
    function setBookmark(url, title, on) {
        Backend.call("web.setBookmark", { url: url, title: title, on: on }, (r, err) => {
            if (err) { page.shell.toast(err, "bad"); return }
            page.bookmarks = r.bookmarks || []
            page.shell.toast(on ? qsTr("Bookmarked %1").arg(title) : qsTr("Removed %1").arg(title), "good")
        })
    }

    readonly property var rows: (!onPage ? [] : [
            failure ? { key: "again", text: qsTr("Try again"), icon: "restart", subtitle: failure, action: () => { page.failure = ""; page.web.front.reload(); page.show(false) } }
                    : { key: "page", text: qsTr("Back to the page"), icon: "back", subtitle: pageTitle, action: () => page.show(false) },
        ]).concat([{ key: "type", text: qsTr("Search or type an address"), icon: "search", action: () => page.type() }],
        shell && shell.runningId && shell.runningGame && shell.runningGame.title
            ? [{ key: "guide", text: qsTr("Find a guide for this game"), icon: "info", subtitle: shell.runningGame.title,
                 action: () => page.go(Web.address(shell.runningGame.title + " walkthrough")) }] : [],
        !onPage || failure ? [] : [
            { key: "reload", text: qsTr("Load the page again"), icon: "restart", action: () => { page.web.front.reload(); page.show(false) } },
            { key: "mark", text: marked ? qsTr("Remove this bookmark") : qsTr("Bookmark this page"), icon: "star",
              action: () => page.setBookmark(page.address, page.pageTitle, !page.marked) },
        ],
        bookmarks.length ? [{ heading: qsTr("Bookmarks") }] : [],
        bookmarks.map(b => ({ key: "b:" + b.url, text: b.title, icon: "globe", bookmark: b, action: () => page.go(b.url) })),
        [{ heading: qsTr("Privacy") },
         { key: "clear", text: qsTr("Clear browsing data"), icon: "trash",
           action: () => confirm.ask(qsTr("Clear browsing data?"), qsTr("You are signed out of every website. Your stores stay signed in, and bookmarks are kept."),
                                     qsTr("Clear"), () => { Web.clear(); page.shell.toast(qsTr("Browsing data cleared"), "good") }) }])

    MenuList {
        id: list
        readonly property var chosen: items[currentIndex] || null
        visible: page.listing && !keyboard.visible
        focus: page.listing
        width: page.listWidth
        height: parent.height
        items: page.rows
        Keys.onPressed: (event) => {
            if (event.key === Buttons.x && chosen && chosen.bookmark) {
                if (!event.isAutoRepeat) page.setBookmark(chosen.bookmark.url, chosen.bookmark.title, false)
                event.accepted = true
            } else if (event.key === Buttons.start && page.onPage) {
                if (!event.isAutoRepeat) page.show(false)
                event.accepted = true
            }
        }
    }

    Item { id: place; anchors.fill: parent }
    Loader {
        id: loader
        property string start: ""
        parent: page.watching ? page : place
        anchors.fill: parent
        z: page.watching ? 200 : 0
        active: start !== ""
        visible: !page.listing
        focus: visible
        sourceComponent: WebSignIn {
            browsing: true
            focus: true
            active: page.inFront && !page.listing
            url: loader.start
            onMenuRequested: page.show(true)
            onCancelRequested: page.onBack()
            onPageLoadFailed: (reason) => {
                page.failure = reason || qsTr("This page did not load")
                pointer = false
                page.show(true)
            }
        }
    }
    // A film playing is not a console left alone.
    Timer {
        interval: 30000
        repeat: true
        running: page.inFront && page.onPage && !page.listing && page.web.front.recentlyAudible === true
        onTriggered: page.shell.wake()
    }

    // What is being typed, above the keyboard.
    Rectangle {
        visible: keyboard.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 }
        width: keyboard.width
        height: 96
        radius: Theme.pill(height)
        color: Theme.surface
        border.color: Theme.hard ? Theme.text : Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 32; rightMargin: 32 }
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideLeft
            textFormat: Text.PlainText
            text: page.typed ? page.typed + "▏" : qsTr("Search or type an address")
            color: page.typed ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.panes ? Theme.textBody : Theme.textLarge
        }
    }
    OnScreenKeyboard {
        id: keyboard
        visible: false
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 40 }
        onTyped: (text) => page.typed += text
        onBackspace: page.typed = page.typed.slice(0, -1)
        onEnter: { const to = Web.address(page.typed); page.stopTyping(); page.go(to) }
        onClosed: page.stopTyping()
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: list }
}

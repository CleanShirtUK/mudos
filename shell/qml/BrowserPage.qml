import QtQuick
import QtQuick.Controls
import Mudos

// Full-viewport web browser with a secondary nav-style control bar directly
// below TopBar. Start (Menu) or Up jumps to the control bar; Left/Right steps
// through Back, Forward, Reload, Address bar, Bookmark and Bookmarks/Menu;
// Down returns to the webpage; Up again reaches TopBar.
SubPage {
    id: page
    objectName: "browserPage"
    zone: "search"
    pane: null
    property string query: ""           // searched for at once
    property var onBackOverride: null   // over a game
    property bool listing: true         // start list (before a page) or Bookmarks & Menu drawer (over a page)
    property string failure: ""
    property string typed: ""
    property var bookmarks: []
    readonly property var web: loader.item
    readonly property bool onPage: !!web && loader.start !== ""
    readonly property string address: onPage ? web.front.url.toString() : ""
    readonly property string pageTitle: onPage ? web.front.title || Web.site(address) : ""
    readonly property bool marked: onPage && bookmarks.some(b => b.url === address)
    readonly property bool canBack: !!(onPage && web.front.canGoBack)
    readonly property bool canForward: !!(onPage && web.front.canGoForward)
    readonly property bool pageLoading: !!(onPage && web.front.loading)
    readonly property bool inFront: visible && (!!onBackOverride || StackView.status === StackView.Active)
    readonly property bool watching: onPage && !listing && !failure && web.fullScreen     // full-screen video
    readonly property bool webActive: inFront && onPage && !listing && !failure && !keyboard.visible && !confirm.visible && webHost.activeFocus

    title: listing || !pageTitle ? qsTr("Web browser") : pageTitle
    detail: listing || !onPage ? "" : Web.site(address)
    hints: {
        if (keyboard.visible || confirm.visible) return []
        if (controlBar.activeFocus) {
            return [
                { button: "a", text: controlBar.actionLabel },
                { button: "b", text: page.onPage && !page.listing ? qsTr("Back to page")
                                   : (page.onBackOverride ? qsTr("Back to game") : qsTr("Back")) },
            ]
        }
        if (page.listing) {
            return [{ button: "a", text: qsTr("Open") }].concat(
                list.chosen && list.chosen.bookmark ? [{ button: "x", text: qsTr("Remove") }] : [],
                [{ button: "b", text: page.onBackOverride ? qsTr("Back to game") : qsTr("Back") }]
            )
        }
        if (page.failure !== "") {
            return [
                { button: "a", text: qsTr("Select") },
                { button: "start", text: qsTr("Address bar") },
                { button: "b", text: page.onBackOverride ? qsTr("Back to game") : qsTr("Back") },
            ]
        }
        if (web && web.pointer) {
            return [
                { button: "a", text: qsTr("Click") },
                { button: "y", text: qsTr("Keyboard") },
                { button: "x", text: qsTr("Hide pointer") },
                { button: "start", text: qsTr("Address bar") },
            ]
        }
        return [
            { button: "a", text: qsTr("Select") },
            { button: "x", text: qsTr("Pointer") },
            { button: "y", text: qsTr("Keyboard") },
            { button: "start", text: qsTr("Address bar") },
            { button: "b", text: qsTr("Back") },
        ]
    }

    Component.onCompleted: {
        Backend.call("web.status", {}, (r, e) => { if (!e && r) page.bookmarks = r.bookmarks || [] })
        if (query) go(Web.address(query))
        else if (shell && shell.browserUrl) go(shell.browserUrl)
        else enterControls("address")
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
        if (web) web.pointer = false
        if (menu) { list.currentIndex = 0; list.forceActiveFocus() }
        else focusContent()
    }
    function focusContent() {
        if (keyboard.visible) { keyboard.forceActiveFocus(); return }
        if (listing) { list.forceActiveFocus(); return }
        if (onPage && failure !== "") { errorList.forceActiveFocus(); return }
        if (onPage && web) { webHost.forceActiveFocus(); web.forceActiveFocus(); return }
        list.forceActiveFocus()
    }
    function enterControls(target) {
        if (target) controlBar.at = target
        else if (!controlBar.controls.includes(controlBar.at)) controlBar.at = "address"
        if (web) web.pointer = false
        controlBar.forceActiveFocus()
    }
    function toggleMenu() {
        if (!onPage) {
            listing = true
            list.currentIndex = 0
            list.forceActiveFocus()
            return
        }
        show(!listing)
    }
    function leave() {
        if (shell) shell.browserUrl = ""     // closed, not left open behind a game
        if (page.onBackOverride) page.onBackOverride()
        else shell.pop(page)
    }
    onBack: () => {
        if (keyboard.visible) { Sounds.play("back"); stopTyping(); return true }
        if (controlBar.activeFocus) {
            Sounds.play("back")
            if (onPage && !listing) focusContent()
            else if (onPage && listing) show(false)
            else leave()
            return true
        }
        if (listing || !web || !web.goBack()) {
            Sounds.play("back")
            if (listing) leave()
            else show(true)
        } else {
            Sounds.play("back")
        }
        return true
    }
    function toggleKeyboard() {
        if (keyboard.visible) stopTyping()
        else if (webActive && web) web.toggleKeyboard()
        else type()
    }
    function type() {
        if (onPage) listing = false
        if (web) web.pointer = false
        typed = ""
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }
    function stopTyping() {
        keyboard.visible = false
        enterControls("address")
    }
    function setBookmark(url, title, on) {
        if (!url) return
        Backend.call("web.setBookmark", { url: url, title: title || Web.site(url), on: on }, (r, err) => {
            if (err) { page.shell.toast(err, "bad"); return }
            page.bookmarks = r.bookmarks || []
            page.shell.toast(on ? qsTr("Bookmarked %1").arg(title || Web.site(url))
                                : qsTr("Removed %1").arg(title || Web.site(url)), "good")
        })
    }

    readonly property var rows: (!onPage ? [] : [
            failure ? { key: "again", text: qsTr("Try again"), icon: "restart", subtitle: failure,
                        action: () => { page.failure = ""; page.web.front.reload(); page.show(false) } }
                    : { key: "page", text: qsTr("Back to the page"), icon: "back", subtitle: pageTitle,
                        action: () => page.show(false) },
        ]).concat(
            [{ key: "type", text: qsTr("Search or enter address"), icon: "search", action: () => page.type() }],
            shell && shell.runningId && shell.runningGame && shell.runningGame.title
                ? [{ key: "guide", text: qsTr("Find a guide for this game"), icon: "info", subtitle: shell.runningGame.title,
                     action: () => page.go(Web.address(shell.runningGame.title + " walkthrough")) }] : [],
            !onPage || failure ? [] : [
                { key: "reload", text: qsTr("Reload page"), icon: "restart",
                  action: () => { page.failure = ""; page.web.front.reload(); page.show(false) } },
                { key: "mark", text: marked ? qsTr("Remove this bookmark") : qsTr("Bookmark this page"),
                  icon: marked ? "solid/star" : "star",
                  action: () => page.setBookmark(page.address, page.pageTitle, !page.marked) },
            ],
            bookmarks.length ? [{ heading: qsTr("Bookmarks") }] : [],
            bookmarks.map(b => ({ key: "b:" + b.url, text: b.title, icon: "globe", bookmark: b, action: () => page.go(b.url) })),
            [{ heading: qsTr("Privacy") },
             { key: "clear", text: qsTr("Clear browsing data"), icon: "trash",
               action: () => confirm.ask(qsTr("Clear browsing data?"),
                                         qsTr("You are signed out of every website. Your stores stay signed in, and bookmarks are kept."),
                                         qsTr("Clear"),
                                         () => { Web.clear(); page.shell.toast(qsTr("Browsing data cleared"), "good") }) }]
        )
    readonly property var errorRows: [
        { key: "retry", text: qsTr("Try again"), icon: "restart", action: () => { page.failure = ""; if (page.web) page.web.front.reload(); page.focusContent() } },
        { key: "edit", text: qsTr("Search or enter address"), icon: "search", action: () => page.type() },
    ]

    FocusScope {
        id: browserShell
        focus: true
        x: Theme.panes ? -page.area.x : 0
        y: Theme.panes ? Theme.barHeight - page.area.y : 0
        width: Theme.panes ? page.width : parent.width
        height: Theme.panes ? page.height - Theme.barHeight - Theme.footHeight : parent.height

        // Secondary browser control bar, immediately under TopBar and matching its look.
        FocusScope {
            id: controlBar
            z: 20
            width: parent.width
            height: 72
            visible: !page.watching
            readonly property int inset: Theme.hard ? 0 : 20
            readonly property var controls: ["back", "forward", "reload", "address", "bookmark", "menu"]
            property string at: "address"
            readonly property string lit: activeFocus ? at : ""
            readonly property string actionLabel: {
                if (at === "back") return qsTr("Back")
                if (at === "forward") return qsTr("Forward")
                if (at === "reload") return qsTr("Reload")
                if (at === "address") return qsTr("Type address")
                if (at === "bookmark") return page.marked ? qsTr("Remove bookmark") : qsTr("Bookmark")
                return qsTr("Bookmarks")
            }

            function activate(key) {
                at = key
                if (key === "back") {
                    if (page.canBack) { Sounds.play("confirm"); page.web.goBack(); page.show(false) }
                    else Sounds.play("edge")
                } else if (key === "forward") {
                    if (page.canForward) { Sounds.play("confirm"); page.web.front.goForward(); page.show(false) }
                    else Sounds.play("edge")
                } else if (key === "reload") {
                    if (page.onPage) {
                        Sounds.play("confirm")
                        page.failure = ""
                        if (page.pageLoading) page.web.front.stop()
                        else page.web.front.reload()
                        page.show(false)
                    } else Sounds.play("edge")
                } else if (key === "address") {
                    Sounds.play("confirm")
                    page.type()
                } else if (key === "bookmark") {
                    if (page.onPage) {
                        Sounds.play("confirm")
                        page.setBookmark(page.address, page.pageTitle, !page.marked)
                    } else Sounds.play("edge")
                } else if (key === "menu") {
                    Sounds.play("confirm")
                    page.toggleMenu()
                }
            }

            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
                    const idx = controls.indexOf(at) + (event.key === Qt.Key_Left ? -1 : 1)
                    if (idx >= 0 && idx < controls.length) { at = controls[idx]; Sounds.play("move") }
                    else if (!event.isAutoRepeat) Sounds.play("edge")
                    event.accepted = true
                } else if (event.key === Qt.Key_Up) {
                    if (!event.isAutoRepeat && page.enterBar()) event.accepted = true
                } else if (event.key === Qt.Key_Down) {
                    Sounds.play("move")
                    page.focusContent()
                    event.accepted = true
                } else if (Buttons.is(event, Buttons.a)) {
                    if (!event.isAutoRepeat) activate(at)
                    event.accepted = true
                } else if (event.key === Buttons.start) {
                    if (!event.isAutoRepeat) {
                        if (page.onPage && page.listing) page.show(false)
                        else if (page.onPage) page.focusContent()
                        else page.focusContent()
                    }
                    event.accepted = true
                }
            }

            component Divide: Rectangle {
                opacity: Theme.hard ? 1 : 0
                width: Theme.edge
                height: controlBar.height - Theme.edge
                color: Theme.text
            }
            component NavSpot: Item {
                id: spot
                property string key: ""
                property string icon: ""
                property real angle: 0
                property bool available: true
                property bool on: false
                property bool accentWhenOn: false
                readonly property bool lit: controlBar.lit === key
                readonly property color ink: lit ? Theme.selectedText
                    : (on && accentWhenOn) ? Theme.accentText : Theme.text
                height: controlBar.height - Theme.edge
                width: 76
                ChosenBlock {
                    anchors {
                        fill: parent
                        margins: Theme.hard ? 0 : 8
                        leftMargin: Theme.hard ? 0 : 4
                        rightMargin: Theme.hard ? 0 : 4
                    }
                    radius: Theme.pill(height)
                    lift: 0
                    chosen: spot.lit
                    inUse: spot.on && !spot.accentWhenOn
                }
                Icon {
                    anchors.centerIn: parent
                    name: spot.icon
                    size: 32
                    rotation: spot.angle
                    color: spot.ink
                    opacity: spot.available ? 1 : 0.32
                }
                TapHandler { onTapped: { Ui.touchMode = true; controlBar.activate(spot.key) } }
            }

            Rectangle { anchors.fill: parent; color: Theme.background }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: Theme.edge; color: Theme.rule }
            Rectangle {
                visible: page.pageLoading
                anchors.bottom: parent.bottom
                height: Math.max(3, Theme.edge + 1)
                width: parent.width * Math.max(0.08, (page.web ? page.web.front.loadProgress : 0) / 100)
                color: Theme.accent
                Behavior on width { NumberAnimation { duration: Motion.ms(140) } }
            }

            Row {
                id: navLeft
                x: controlBar.inset
                NavSpot { key: "back"; icon: "back"; available: page.canBack }
                NavSpot { key: "forward"; icon: "back"; angle: 180; available: page.canForward }
                NavSpot { key: "reload"; icon: "restart"; available: page.onPage }
                Divide {}
            }

            Row {
                id: navRight
                anchors.right: parent.right
                anchors.rightMargin: controlBar.inset
                Divide {}
                NavSpot {
                    key: "bookmark"
                    icon: page.marked ? "solid/star" : "star"
                    available: page.onPage
                    on: page.marked
                    accentWhenOn: true
                }
                NavSpot {
                    key: "menu"
                    icon: "library"
                    on: page.onPage && page.listing
                }
            }

            // Address / Search bar filling the center between navigation and bookmark controls.
            Item {
                id: addressSpot
                readonly property bool lit: controlBar.lit === "address"
                x: navLeft.x + navLeft.width
                width: Math.max(160, navRight.x - x)
                height: controlBar.height - Theme.edge

                Rectangle {
                    anchors {
                        fill: parent
                        topMargin: Theme.hard ? 8 : 10
                        bottomMargin: Theme.hard ? 8 : 10
                        leftMargin: 16
                        rightMargin: 16
                    }
                    visible: !addressSpot.lit
                    radius: Theme.pill(height)
                    color: Theme.surface
                    border.width: Theme.edge
                    border.color: Theme.rule
                }
                ChosenBlock {
                    anchors {
                        fill: parent
                        topMargin: Theme.hard ? 0 : 10
                        bottomMargin: Theme.hard ? 0 : 10
                        leftMargin: Theme.hard ? 0 : 16
                        rightMargin: Theme.hard ? 0 : 16
                    }
                    radius: Theme.pill(height)
                    lift: 0
                    chosen: addressSpot.lit
                    inUse: false
                }
                Icon {
                    id: addrIcon
                    x: 34
                    anchors.verticalCenter: parent.verticalCenter
                    name: page.onPage ? "globe" : "search"
                    size: 26
                    color: addressSpot.lit ? Theme.selectedText : Theme.textDim
                }
                Text {
                    anchors {
                        left: addrIcon.right
                        leftMargin: 14
                        right: parent.right
                        rightMargin: 32
                        verticalCenter: parent.verticalCenter
                    }
                    text: page.onPage && page.address ? page.address : qsTr("Search or enter address…")
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: addressSpot.lit ? Theme.selectedText : (page.onPage ? Theme.text : Theme.textDim)
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    font.weight: addressSpot.lit ? Theme.labelWeight : Font.Normal
                }
                TapHandler { onTapped: { Ui.touchMode = true; controlBar.activate("address") } }
            }
        }

        // Full-viewport content region below the secondary control bar.
        Item {
            id: viewport
            x: 0
            y: controlBar.height
            width: parent.width
            height: parent.height - controlBar.height

            // Webpage container (fills 100% of viewport; reparents to page for full-screen video).
            FocusScope {
                id: webHost
                anchors.fill: parent
                visible: page.onPage && page.failure === ""
                Keys.onPressed: (event) => {
                    if (event.key === Qt.Key_Up && !event.isAutoRepeat) {
                        Sounds.play("move")
                        page.enterControls()
                        event.accepted = true
                    }
                }
                Loader {
                    id: loader
                    property string start: ""
                    parent: page.watching ? page : webHost
                    anchors.fill: parent
                    z: page.watching ? 200 : 0
                    active: start !== ""
                    visible: page.onPage && page.failure === ""
                    focus: visible
                    sourceComponent: WebSignIn {
                        browsing: true
                        focus: true
                        active: page.webActive
                        url: loader.start
                        onMenuRequested: page.enterControls("address")
                        onCancelRequested: page.onBack()
                        onPageLoadStarted: page.failure = ""
                        onPageLoadFailed: (reason) => {
                            page.failure = reason || qsTr("This page did not load")
                            pointer = false
                            errorList.currentIndex = 0
                            errorList.forceActiveFocus()
                        }
                    }
                }
            }

            // Clean page load error view inside the viewport.
            FocusScope {
                id: errorView
                anchors.fill: parent
                visible: page.onPage && page.failure !== "" && !page.listing && !keyboard.visible
                Keys.onPressed: (event) => {
                    if (event.key === Qt.Key_Up && !event.isAutoRepeat) {
                        Sounds.play("move")
                        page.enterControls("address")
                        event.accepted = true
                    } else if (event.key === Buttons.start && !event.isAutoRepeat) {
                        page.enterControls("address")
                        event.accepted = true
                    }
                }
                Column {
                    anchors.centerIn: parent
                    width: Math.min(720, parent.width - 2 * Theme.margin)
                    spacing: 28
                    Notice {
                        width: parent.width
                        emphasis: true
                        text: qsTr("This page did not load")
                        detail: page.failure
                    }
                    MenuList {
                        id: errorList
                        focus: true
                        width: parent.width
                        height: Math.min(320, Math.max(contentHeight, 2 * Theme.row + 24))
                        items: page.errorRows
                    }
                }
            }

            // Start screen (when no webpage is loaded yet) OR right-side Bookmarks & Menu drawer over the page.
            FocusScope {
                id: menuLayer
                anchors.fill: parent
                z: 40
                visible: page.listing && !keyboard.visible

                Rectangle {
                    visible: page.onPage
                    anchors.fill: parent
                    color: Theme.scrim
                    TapHandler { onTapped: { Ui.touchMode = true; page.show(false) } }
                }
                Rectangle {
                    id: drawerBg
                    visible: page.onPage
                    anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
                    width: Math.min(640, parent.width - 96)
                    color: Theme.surface
                    Rectangle { width: Theme.edge; height: parent.height; color: Theme.rule }
                    Text {
                        id: drawerHeading
                        x: 32; y: 28
                        width: parent.width - 64
                        text: qsTr("Bookmarks & Menu")
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: Theme.text
                        font.family: Theme.headingFont
                        font.pixelSize: Theme.textLarge
                        font.weight: Theme.headingWeight
                    }
                }
                MenuList {
                    id: list
                    readonly property var chosen: items[currentIndex] || null
                    focus: true
                    x: page.onPage ? drawerBg.x + 8 : Theme.margin - 24
                    y: page.onPage ? drawerHeading.y + drawerHeading.implicitHeight + 20 : 28
                    width: page.onPage ? drawerBg.width - 16 : Math.min(page.listWidth, parent.width - 2 * (Theme.margin - 24))
                    height: parent.height - y - 16
                    items: page.rows
                    Keys.onPressed: (event) => {
                        if (event.key === Buttons.x && chosen && chosen.bookmark) {
                            if (!event.isAutoRepeat) page.setBookmark(chosen.bookmark.url, chosen.bookmark.title, false)
                            event.accepted = true
                        } else if (page.onPage && (event.key === Qt.Key_Left || event.key === Buttons.start)) {
                            if (!event.isAutoRepeat) { Sounds.play("back"); page.show(false) }
                            event.accepted = true
                        }
                    }
                }
                Keys.onPressed: (event) => {
                    if (event.key === Qt.Key_Up && !event.isAutoRepeat) {
                        Sounds.play("move")
                        page.enterControls(page.onPage ? "menu" : "address")
                        event.accepted = true
                    } else if (page.onPage && event.key === Buttons.start && !event.isAutoRepeat) {
                        Sounds.play("back")
                        page.show(false)
                        event.accepted = true
                    }
                }
            }
        }

        // Address entry overlay (OnScreenKeyboard + physical keyboard input).
        Rectangle {
            visible: keyboard.visible
            anchors.fill: parent
            z: 50
            color: Theme.scrim
            TapHandler { onTapped: { Ui.touchMode = true; page.stopTyping() } }
        }
        Rectangle {
            visible: keyboard.visible
            z: 60
            anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 }
            width: keyboard.width
            height: 96
            radius: Theme.pill(height)
            color: Theme.surface
            border.color: Theme.hard ? Theme.text : Theme.accent
            border.width: Math.max(2, Theme.edge)
            Text {
                anchors { fill: parent; leftMargin: 32; rightMargin: 32 }
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideLeft
                textFormat: Text.PlainText
                text: page.typed ? page.typed + "▏" : qsTr("Search or enter address…")
                color: page.typed ? Theme.text : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.panes ? Theme.textBody : Theme.textLarge
            }
        }
        OnScreenKeyboard {
            id: keyboard
            visible: false
            z: 60
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 40 }
            onTyped: (text) => page.typed += text
            onBackspace: page.typed = page.typed.slice(0, -1)
            onEnter: {
                const raw = page.typed.trim()
                if (!raw) { page.stopTyping(); return }
                const to = Web.address(raw)
                keyboard.visible = false
                page.go(to)
            }
            onClosed: page.stopTyping()
        }
    }

    // A film playing is not a console left alone.
    Timer {
        interval: 30000
        repeat: true
        running: page.inFront && page.onPage && !page.listing && !page.failure && page.web.front.recentlyAudible === true
        onTriggered: page.shell.wake()
    }

    ConfirmDialog {
        id: confirm
        parent: page
        anchors.fill: parent
        returnFocus: list
    }
}

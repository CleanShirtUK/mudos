import QtQuick
import Mudos

// The top level: a glass capsule of spaces floating at the top centre, the
// space below it. The bumpers move the lens along the capsule.
FocusScope {
    id: page
    property var shell
    property int tab: 0
    readonly property var tabs: [qsTr("Home"), qsTr("Library"), qsTr("Ready to install"), qsTr("Store"), qsTr("Friends"), qsTr("System")]
    function showTab(i) {
        const was = tab
        tab = (i + tabs.length) % tabs.length
        // A lens in the new space flies in from the edge the space comes from,
        // not across from this one's (Motion.lensEntry).
        if (tab !== was) { Motion.lensEntry = i > was ? 1 : -1; Motion.lensEntryAt = Date.now() }
        Motion.lensCut = true
        content.children[tab].forceActiveFocus()
        Motion.lensCut = false
        if (tab !== was) Motion.lensAt = 0
        if (tab !== 0) Ui.liquidHero = null
        if (tab === was) return
        // Which way: the way the lens went (wrapping round goes on round).
        dir = i > was ? 1 : -1
        changeOver(was)
        Motion.cue("space", { direction: dir > 0 ? "right" : "left" })
    }
    // ---- changing space: the old one leaves the way you went, the new one
    // arrives from the other side and its cards land in order (Choreo) ----
    property int dir: 1
    property int leavingTab: -1
    property real outX: 0
    property real outFade: 1
    property real inX: 0
    property real inFade: 1
    function shows(i) { return tab === i || leavingTab === i || warming === i }
    // Behind the boot screen (Motion.booting: it covers everything), each
    // other space is shown in turn for a moment: drawn once (its shaders,
    // its textures, its cards) and its data asked for, so a first visit costs
    // no more than any other. It stops the moment the boot screen goes.
    property int warming: -1
    property int warmNext: 1
    Timer {
        id: warmStep
        // Long enough for a space's data to come and be drawn too (boot
        // time matters less than a smooth first visit).
        interval: 600
        repeat: true
        running: Motion.booting
        Component.onCompleted: if (Motion.booting) Motion.warmed = false
        onTriggered: {
            while (page.warmNext < page.tabs.length && page.warmNext === page.tab) page.warmNext++
            if (page.warmNext >= page.tabs.length) { page.warming = -1; Motion.warmed = true; stop(); return }
            page.warming = page.warmNext++
        }
        onRunningChanged: if (!running) page.warming = -1
    }
    function changeOver(was) {
        changing.stop()
        if (!Motion.full) { leavingTab = -1; inX = 0; inFade = 1; return }
        leavingTab = was
        outX = 0; outFade = 1
        inX = dir * 90; inFade = 0
        changing.start()
    }
    ParallelAnimation {
        id: changing
        SequentialAnimation {
            ParallelAnimation {
                NumberAnimation { target: page; property: "outX"; to: -page.dir * 170; duration: Motion.ms(230); easing.type: Easing.InCubic }
                NumberAnimation { target: page; property: "outFade"; to: 0; duration: Motion.ms(200); easing.type: Easing.InQuad }
            }
            PropertyAction { target: page; property: "leavingTab"; value: -1 }
        }
        SpringAnimation { target: page; property: "inX"; to: 0; spring: Motion.spring(Motion.springs.page.spring); damping: Motion.damping(Motion.springs.page.damping); epsilon: 0.2 }
        NumberAnimation { target: page; property: "inFade"; to: 1; duration: Motion.ms(260); easing.type: Easing.OutCubic }
    }
    // Each space has its own shade of the flavour in the lines (Motion.hue).
    readonly property var hues: [0, -0.025, -0.012, 0.055, 0.025, -0.045]
    Binding { target: Motion; property: "hue"; value: page.hues[page.tab] || 0 }
    // Starts on Home without taking the controller: a theme switched from a
    // page leaves that page on top, and it keeps the controller.
    Component.onCompleted: content.children[0].focus = true
    Keys.onPressed: (event) => {
        if (event.key === Buttons.lb) { showTab(tab - 1); event.accepted = true }
        else if (event.key === Buttons.rb) { showTab(tab + 1); event.accepted = true }
        else if (event.key === Buttons.start) { showTab(5); event.accepted = true }
    }
    // Friends and System are no longer shaded behind: every panel's glass is
    // dense enough to read on (Glass), the same in every space.
    Item {
        id: content
        anchors.fill: parent
        LiquidRecent { anchors.fill: parent; ownHints: false; shell: page.shell; visible: page.shows(0); front: page.tab === 0
            opacity: page.tab === 0 ? page.inFade : page.outFade
            transform: Translate { x: page.tab === 0 ? page.inX : page.outX } }
        LibraryTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 170; visible: page.shows(1)
            opacity: page.tab === 1 ? page.inFade : page.outFade
            transform: Translate { x: page.tab === 1 ? page.inX : page.outX } }
        AvailableTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 170; visible: page.shows(2)
            opacity: page.tab === 2 ? page.inFade : page.outFade
            transform: Translate { x: page.tab === 2 ? page.inX : page.outX } }
        StoreTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 170; visible: page.shows(3)
            opacity: page.tab === 3 ? page.inFade : page.outFade
            transform: Translate { x: page.tab === 3 ? page.inX : page.outX } }
        FriendsTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 190; visible: page.shows(4)
            opacity: page.tab === 4 ? page.inFade : page.outFade
            transform: Translate { x: page.tab === 4 ? page.inX : page.outX } }
        SystemTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 190; showTitle: false; visible: page.shows(5)
            opacity: page.tab === 5 ? page.inFade : page.outFade
            transform: Translate { x: page.tab === 5 ? page.inX : page.outX } }
    }
    // One hint bar for every space: changing space, its labels roll to the
    // new space's instead of two bars crossing as the spaces slide.
    HintBar {
        id: spaceHints
        readonly property Item front: content.children[page.tab] || null
        Choreo { id: spaceHintsEnter; target: spaceHints; kinds: ["boot"]; bootDelay: 1300; distance: 30 }
        transform: [spaceHintsEnter.shift]
        opacity: spaceHintsEnter.fade
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 48 }
        hints: front && front.hints ? front.hints : []
    }
    LiquidTabs {
        // Left-aligned with the page margin so Home/Library/Available tabs line
        // up cleanly above the source chip bar.
        anchors { top: parent.top; topMargin: 40; left: parent.left; leftMargin: Theme.margin }
        tabs: page.tabs
        current: page.tab
        room: status.x - Theme.margin - 40
        opacity: Ui.sheetsOpen > 0 ? 0 : 1
    }
    Row {
        id: status
        anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 70 }
        spacing: 22
        Choreo { id: statusEnter; target: status; kinds: ["boot"]; bootDelay: 1250; distance: 40 }
        transform: [statusEnter.shift]
        opacity: Ui.sheetsOpen > 0 ? 0 : statusEnter.fade
        StatusRow {
            anchors.verticalCenter: parent.verticalCenter
        }
        Image {
            anchors.verticalCenter: parent.verticalCenter
            width: 30; height: 30
            source: "qrc:/qt/qml/Mudos/assets/mudos-mark-white.svg"
            sourceSize: Qt.size(60, 60)
            fillMode: Image.PreserveAspectFit
            opacity: 0.78
            smooth: true
        }
    }
    // Hidden behind the boot splash while it waits; the finish brings it in.
    // While a space warms (above) it is drawn, at an opacity nobody can see
    // (at 0 the renderer would skip it, and nothing would be drawn once).
    opacity: Motion.booting ? (warming >= 0 ? 0.004 : 0) : 1
}

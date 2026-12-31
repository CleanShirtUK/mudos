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
        content.children[tab].forceActiveFocus()
        if (tab !== 0) Ui.liquidHero = null
        if (tab === was) return
        changeOver()
        // Which way: the way the lens went (wrapping round goes on round).
        Motion.cue("space", { direction: i > was ? "right" : "left" })
    }
    // ---- changing space: the old one goes at once, the new one fades in where
    // it stands. Nothing slides: its glass bends what is behind it from the start.
    property real inFade: 1
    function shows(i) { return tab === i || warming === i }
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
    function changeOver() {
        if (!Motion.full) { inFade = 1; return }
        inFade = 0
        arriving.restart()
    }
    NumberAnimation { id: arriving; target: page; property: "inFade"; to: 1; duration: Motion.settleTime; easing.type: Motion.curve }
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
            opacity: page.inFade }
        LibraryTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 170; visible: page.shows(1)
            opacity: page.inFade }
        AvailableTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 170; visible: page.shows(2)
            opacity: page.inFade }
        StoreTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 170; visible: page.shows(3)
            opacity: page.inFade }
        FriendsTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 190; visible: page.shows(4)
            opacity: page.inFade }
        SystemTab { anchors.fill: parent; ownHints: false; shell: page.shell; topInset: 190; showTitle: false; visible: page.shows(5)
            opacity: page.inFade }
    }
    // One hint bar for every space: changing space, its labels roll to the
    // new space's instead of two bars crossing.
    HintBar {
        id: spaceHints
        readonly property Item front: content.children[page.tab] || null
        Choreo { id: spaceHintsEnter; target: spaceHints; kinds: ["boot"] }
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
        opacity: Ui.sheetsOpen > 0 ? 0 : entrance
    }
    Row {
        id: status
        anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 70 }
        spacing: 22
        Choreo { id: statusEnter; target: status; kinds: ["boot"] }
        transform: [statusEnter.shift]
        opacity: Ui.sheetsOpen > 0 ? 0 : statusEnter.fade
        StatusRow {
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    // Hidden behind the boot splash while it waits; the finish brings it in.
    // While a space warms (above) it is drawn, at an opacity nobody can see
    // (at 0 the renderer would skip it, and nothing would be drawn once).
    opacity: Motion.booting ? (warming >= 0 ? 0.004 : 0) : 1
}

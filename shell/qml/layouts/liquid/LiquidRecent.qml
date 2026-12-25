import QtQuick
import Mudos

// Liquid Home: unified GameCard design with clean spacing (zero card overlap),
// subtle glass bezel, badges for Recently Installed / Recently Added, and smooth
// hero backdrop updates.
FocusScope {
    id: tab
    property var shell
    // Its hints, for a bar shared between spaces (LiquidHome sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: homeHints.hints
    readonly property var currentEntry: row.currentIndex >= 0 && row.currentIndex < feed.items.length ? feed.items[row.currentIndex] : null
    readonly property var current: currentEntry ? currentEntry.game : null
    readonly property bool currentRunning: !!current && shell && shell.runningId === current.id
    // The hero is this row's only while Home is the space in front: not while
    // it slides out (still visible) after the controller moved on.
    property bool front: true
    onCurrentChanged: if (front && visible) Ui.liquidHero = current
    onFrontChanged: if (front) Ui.liquidHero = current
    onVisibleChanged: if (visible && front) Ui.liquidHero = current

    // The lines lean towards the chosen card while the row has the controller.
    Binding { target: Motion; property: "focusPull"; value: 0.9; when: tab.visible && row.activeFocus }
    HomeFeed {
        id: feed
        runningId: tab.shell ? tab.shell.runningId : ""
        onCountChanged: if (count && (row.currentIndex < 0 || row.currentIndex >= count)) row.currentIndex = 0
    }

    // ---- the chosen game: its title, its line, and what there is to know ----
    // A change of game while the player is moving fast just updates; once
    // the selection rests between moves, the new words rise in, one after
    // another, from the way the selection went (Motion).
    property real changedAt: 0
    property int travel: 1
    property int lastShown: 0
    property bool wordsMoving: false
    onCurrentEntryChanged: {
        const now = Date.now()
        travel = row.currentIndex >= lastShown ? 1 : -1
        Motion.heroDirection = travel
        lastShown = row.currentIndex
        wordsMoving = Motion.full && now - changedAt > 260 && changedAt > 0
        changedAt = now
        if (wordsMoving) wordsIn.restart()
        else { wordsIn.stop(); wordsShift = 0; wordsFade = 1; wordsPlayed = 99 }
    }
    property real wordsShift: 0
    property real wordsFade: 1
    property real wordsPlayed: 99     // how many words (and facts) are in
    ParallelAnimation {
        id: wordsIn
        NumberAnimation { target: tab; property: "wordsPlayed"; from: 0; to: 30; duration: Motion.ms(30 * 38) }
        SpringAnimation { target: tab; property: "wordsShift"; from: tab.travel * 26; to: 0; spring: Motion.spring(3); damping: Motion.damping(0.4); epsilon: 0.1 }
    }
    // Each word's (or fact's) own share of the entrance.
    function wordIn(i) { return Math.max(0, Math.min(1, wordsPlayed - i * 0.9)) }

    // Readability over the art, at an angle: darker behind the title and
    // facts at the top left and behind the description at the right.
    ShaderEffect {
        anchors.fill: parent
        visible: !!tab.current
        opacity: wordsEnter.fade
        property real aspect: width / Math.max(1, height)
        property real strength: 0.55
        property real split: 0.5
        fragmentShader: "qrc:/shaders/homescrim.frag.qsb"
    }
    Halo { target: heroWords }   // over the hero art: a soft glow behind the words
    Column {
        id: heroWords
        visible: !!tab.current
        // At boot the title rises in after the bar, before the cards.
        Choreo { id: wordsEnter; target: heroWords; kinds: ["boot"]; bootDelay: 760; distance: 50 }
        transform: [wordsEnter.shift]
        opacity: wordsEnter.fade
        x: Theme.margin; y: 210
        width: parent.width - 2 * Theme.margin
        spacing: 12
        Flow {   // the whole title, never cut (F22), a word at a time
            id: titleWords
            width: parent.width
            spacing: Math.round(Theme.textHero * 0.26)
            Repeater {
                model: tab.current ? tab.current.title.split(/\s+/).filter(w => w) : []
                Text {
                    required property string modelData
                    required property int index
                    text: modelData
                    color: "white"
                    font.family: Theme.displayFont
                    font.pixelSize: Theme.textHero
                    font.weight: Font.Bold
                    style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.35)
                    // (A word longer than the line shrinks to fit rather than being cut.)
                    width: Math.min(implicitWidth, titleWords.width)
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Theme.textTitle
                    opacity: tab.wordIn(index)
                    transform: Translate { x: tab.wordsShift * (1 - tab.wordIn(index)) * 1.5; y: (1 - tab.wordIn(index)) * 22 }
                }
            }
        }
        Text {
            id: subheading
            text: {
                const g = tab.current
                if (!g) return ""
                if (tab.currentRunning && !tab.shell.launchCover) return Format.spaced([qsTr("Paused"), Format.sourceName(g)])
                const parts = [Format.sourceName(g)]
                if (!g.installed) parts.push(qsTr("Recently added"), qsTr("Ready to install"))
                else if (tab.currentEntry && tab.currentEntry.badge === "Installed") parts.push(qsTr("Recently installed"))
                return Format.spaced(parts)
            }
            color: Qt.rgba(1, 1, 1, 0.88)
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            opacity: tab.wordIn(titleWords.children.length)
        }
    }

    // What there is to know (4.14), in the room between the words and the
    // cards: the facts Blades shows (Format.gameFacts) down the left, what
    // the game is in as many whole lines as fit on the right. The facts sit on
    // the art with a soft halo; the description has a glass panel behind it
    // (owner's call, 2026-12-23).
    readonly property var facts: Format.gameFacts(current)
    readonly property string about: current && current.description ? current.description.replace(/\s+/g, " ").trim() : ""
    readonly property real aboutTop: heroWords.y + heroWords.height + 30
    readonly property real aboutBottom: row.y + (row.height - 360) / 2 - 36
    readonly property real aboutRoom: aboutBottom - aboutTop
    readonly property real factHeight: 40
    readonly property real lineHeight: Math.round(Theme.textSmall * 1.36)
    readonly property int factsShown: Math.max(0, Math.min(facts.length, Math.floor(aboutRoom / factHeight)))
    // The description at the right runs from the top of the line under the
    // title down to the foot of the facts at their most (five rows), so it
    // keeps the same box whichever game is chosen.
    readonly property int factsMost: Math.max(0, Math.min(5, Math.floor(aboutRoom / factHeight)))
    readonly property real aboutTextTop: heroWords.y + subheading.y
    readonly property real aboutTextBottom: aboutTop + factsMost * factHeight
    readonly property real aboutPad: 20   // the panel's room around the words, top and bottom (28 at the sides)
    readonly property int aboutLines: Math.max(0, Math.floor((aboutTextBottom - aboutTextTop - 2 * aboutPad) / lineHeight))
    // Whole sentences only, as on the game's page (F22): as many as fit in
    // those lines. Only when the first alone is too long is it cut short.
    property string aboutShown: ""
    function fitAbout() {
        const t = tab.about, lines = tab.aboutLines   // (about alone is the Item below)
        if (!t || lines <= 0 || aboutText.width <= 0) { aboutShown = ""; return }
        const re = /[.!?…]["')\]]?(?=\s|$)/g
        let best = "", m
        while ((m = re.exec(t)) !== null) {
            const cut = t.slice(0, m.index + m[0].length)
            aboutFit.text = cut
            if (aboutFit.lineCount > lines) break
            best = cut
        }
        if (!best) { aboutFit.text = t; if (aboutFit.lineCount <= lines) best = t }
        aboutShown = best || t      // the first sentence alone too long: elided
    }
    Timer { id: refit; interval: 0; onTriggered: tab.fitAbout() }
    onAboutChanged: refit.restart()
    onAboutLinesChanged: refit.restart()
    readonly property real factsWidth: 600
    readonly property int factGap: 18
    readonly property real factLabelMin: 96
    readonly property real factLabelPad: 4
    readonly property real factLabelMax: 190   // never crush values below the old 392px column
    readonly property real factLabelWidth: Math.min(factLabelMax, Math.max(factLabelMin, Math.ceil(measuredFactLabelWidth) + factLabelPad))
    property real measuredFactLabelWidth: 0
    TextMetrics {   // widest Format.gameFacts label, matching the rendered uppercase/tracked style
        id: factLabelMetrics
        font.family: Theme.font
        font.pixelSize: Theme.textSmall - 4
        font.weight: Font.DemiBold
        font.capitalization: Font.AllUppercase
        font.letterSpacing: 1
        onFontChanged: tab.measureFactLabels()
    }
    function measureFactLabels() {
        if (!factLabelMetrics) return
        const labels = [
            qsTr("Last played"), qsTr("Play time"),
            qsTr("Genre"), qsTr("Players"), qsTr("Developer")
        ]
        for (const entry of tab.facts) if (entry && entry[0]) labels.push(entry[0])
        let widest = 0
        for (const label of labels) {
            factLabelMetrics.text = label
            if (factLabelMetrics.advanceWidth > widest) widest = factLabelMetrics.advanceWidth
        }
        measuredFactLabelWidth = widest
    }
    onFactsChanged: measureFactLabels()
    Component.onCompleted: measureFactLabels()
    Item {
        id: about
        visible: !!tab.current
        x: Theme.margin
        y: tab.aboutTop
        width: parent.width - 2 * Theme.margin
        height: Math.max(0, tab.aboutRoom)
        Choreo { id: aboutEnter; target: about; kinds: ["boot"]; bootDelay: 860; distance: 50 }
        transform: [aboutEnter.shift]
        opacity: aboutEnter.fade

        Halo { target: factCol }
        Column {
            id: factCol
            width: tab.factsWidth
            Repeater {
                model: tab.facts.slice(0, tab.factsShown)
                Row {
                    required property var modelData
                    required property int index
                    height: tab.factHeight
                    spacing: tab.factGap
                    opacity: tab.wordIn(index + 2)
                    transform: Translate { x: tab.wordsShift * (1 - tab.wordIn(index + 2)) }
                    Text {
                        width: tab.factLabelWidth
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData[0]
                        color: Qt.rgba(1, 1, 1, 0.66)
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall - 4
                        font.weight: Font.DemiBold
                        font.capitalization: Font.AllUppercase
                        font.letterSpacing: 1
                        elide: Text.ElideRight
                        style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
                    }
                    Text {
                        width: tab.factsWidth - tab.factLabelWidth - tab.factGap
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData[1]
                        color: "white"
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody - 2
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                        style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
                    }
                }
            }
        }
        Text {   // measures: how many lines a cut of the description takes
            id: aboutFit
            visible: false
            width: aboutText.width
            font: aboutText.font
            lineHeight: tab.lineHeight
            lineHeightMode: Text.FixedHeight
            wrapMode: Text.WordWrap
        }
        Glass {   // the description has a panel behind it (owner, 2026-12-23); the facts do not
            id: aboutPanel
            visible: opacity > 0.01
            x: aboutText.x + aboutText.width - aboutText.contentWidth - 28
            y: aboutText.y - tab.aboutPad
            width: aboutText.contentWidth + 56
            height: aboutText.contentHeight + 2 * tab.aboutPad
            radius: Theme.radiusLarge
            opacity: tab.aboutPanelIn
            scale: 0.96 + 0.04 * tab.aboutPanelIn
            transformOrigin: Item.TopRight
            // Its size eases to new words (as the side panels do), but not
            // while it comes or goes: it appears at its size.
            readonly property bool easing: Motion.full && tab.aboutPanelIn > 0.99
            Behavior on height { enabled: aboutPanel.easing; NumberAnimation { duration: Motion.ms(260); easing.type: Easing.OutCubic } }
            Behavior on x { enabled: aboutPanel.easing; NumberAnimation { duration: Motion.ms(260); easing.type: Easing.OutCubic } }
            Behavior on width { enabled: aboutPanel.easing; NumberAnimation { duration: Motion.ms(260); easing.type: Easing.OutCubic } }
        }
        Text {   // what it is: whole lines only (never clip)
            id: aboutText
            visible: tab.aboutDisplayed !== ""
            // At the right, set to the right edge: it balances the title and
            // facts at the left.
            width: Math.min(820, parent.width - (tab.factsShown > 0 ? tab.factsWidth + 80 : 0))
            onWidthChanged: refit.restart()
            x: parent.width - width - 28   // inside its panel, which ends at the margin
            horizontalAlignment: Text.AlignRight
            y: tab.aboutTextTop - tab.aboutTop + tab.aboutPad
            text: tab.aboutDisplayed
            color: Qt.rgba(1, 1, 1, 0.9)
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            lineHeight: tab.lineHeight
            lineHeightMode: Text.FixedHeight
            wrapMode: Text.WordWrap
            maximumLineCount: Math.max(1, tab.aboutLines)
            elide: Text.ElideRight
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
            opacity: tab.aboutTextIn * tab.aboutPanelIn
        }
    }
    // The description's panel comes and goes, and its words change, as the
    // side panels' do (DetailPanel): it fades and grows in when there is a
    // description, fades out when there is none; between two, the words fade
    // out, the panel eases to the new size, and the new words fade in.
    property string aboutDisplayed: ""
    property real aboutPanelIn: 0
    property real aboutTextIn: 1
    onAboutShownChanged: aboutSwap.go()
    QtObject {
        id: aboutSwap
        function go() {
            const next = tab.aboutShown
            aboutChange.stop(); aboutSpawn.stop(); aboutDespawn.stop()
            if (!Motion.full) {
                tab.aboutDisplayed = next; tab.aboutPanelIn = next ? 1 : 0; tab.aboutTextIn = 1
                return
            }
            if (next === tab.aboutDisplayed) { if (next) aboutSpawn.start(); return }
            if (!next) { aboutDespawn.start(); return }
            if (tab.aboutDisplayed === "" || tab.aboutPanelIn < 0.5) {
                tab.aboutDisplayed = next; tab.aboutTextIn = 1; aboutSpawn.start()
            } else aboutChange.start()
        }
    }
    NumberAnimation { id: aboutSpawn; target: tab; property: "aboutPanelIn"; to: 1; duration: Motion.ms(280); easing.type: Easing.OutCubic }
    SequentialAnimation {
        id: aboutDespawn
        NumberAnimation { target: tab; property: "aboutPanelIn"; to: 0; duration: Motion.ms(200); easing.type: Easing.InCubic }
        PropertyAction { target: tab; property: "aboutDisplayed"; value: "" }
    }
    SequentialAnimation {
        id: aboutChange
        ParallelAnimation {
            NumberAnimation { target: tab; property: "aboutTextIn"; to: 0; duration: Motion.ms(120); easing.type: Easing.InQuad }
            NumberAnimation { target: tab; property: "aboutPanelIn"; to: 1; duration: Motion.ms(120) }
        }
        ScriptAction { script: tab.aboutDisplayed = tab.aboutShown }
        PauseAnimation { duration: Motion.ms(80) }
        NumberAnimation { target: tab; property: "aboutTextIn"; to: 1; duration: Motion.ms(240); easing.type: Easing.OutCubic }
    }

    ListView {
        id: row
        focus: true
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; bottomMargin: 130 }
        height: 432
        orientation: ListView.Horizontal
        leftMargin: Theme.margin
        rightMargin: Theme.margin
        // Generous gap: 240px card + 8px glass margin each side + 1.06 scale leaves >20px crisp gap.
        spacing: 48
        model: feed.model
        // A game that moves (just played) or arrives: the others slide over.
        displaced: Transition { enabled: Motion.full; NumberAnimation { properties: "x"; duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }
        move: Transition { enabled: Motion.full; NumberAnimation { properties: "x"; duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }
        // Keep LiquidGlass cards out of an offscreen FBO so screen-space refraction
        // stays aligned and never drops cards on Liquid Home.
        clip: false
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: Theme.margin
        preferredHighlightEnd: width - Theme.margin - 260
        highlightMoveDuration: Theme.normal
        keyNavigationEnabled: true
        cacheBuffer: 1200
        // The selection flows along the row; the ribbons drift with it.
        CardLens { id: homeLens; view: row }
        property int lastIndex: 0
        onCurrentIndexChanged: {
            if (activeFocus && currentIndex !== lastIndex) {
                Motion.nudge(currentIndex - lastIndex)
                Sounds.play("move")
            }
            lastIndex = currentIndex
        }
        delegate: Item {
            id: slot
            required property string key
            readonly property var modelData: feed.entryFor(key)
            required property int index
            readonly property bool isSel: ListView.isCurrentItem && row.activeFocus
            readonly property Item lensTarget: homeCard
            width: 240
            height: row.height
            z: isSel ? 2 : 1
            GameCard {
                id: homeCard
                anchors.verticalCenter: parent.verticalCenter
                lensed: homeLens.wanted
                lean: homeLens.velocity
                neighbour: row.activeFocus && Math.abs(slot.index - row.currentIndex) === 1 ? slot.index - row.currentIndex : 0
                game: slot.modelData.game
                badge: slot.modelData.badge === "Installed" ? "" : slot.modelData.badge   // said under the title
                badgeTone: slot.modelData.badgeTone
                readonly property var job: slot.modelData.game && slot.modelData.game.id ? tab.shell.jobFor(slot.modelData.game.id) : null
                progress: job ? job.progress : -2
                selected: slot.isSel
                caption: false
                onActivated: {
                    row.currentIndex = slot.index
                    if (slot.modelData.game && slot.modelData.game.id)
                        tab.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: tab.shell, gameId: slot.modelData.game.id })
                }
            }
        }
        Keys.onPressed: (event) => {
            const end = event.key === Qt.Key_Right ? count - 1 : event.key === Qt.Key_Left ? 0 : -1
            if (currentIndex === end && !event.isAutoRepeat) Sounds.play("edge")
            if (!tab.current) {
                if (Buttons.is(event, Buttons.a)) { tab.shell.takeFirstStep(); event.accepted = true }
                return
            }
            // OBS-01: A always opens the game's page (as SteamOS does);
            // X is the shortcut: Play / Resume, or Install.
            if (Buttons.is(event, Buttons.a)) {
                tab.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: tab.shell, gameId: tab.current.id })
                event.accepted = true
            } else if (event.key === Buttons.x) {
                if (tab.current.installed) tab.shell.launch(tab.current.id)
                else tab.shell.install(tab.current.id)
                event.accepted = true
            } else if (event.key === Buttons.y && tab.currentRunning) {
                tab.shell.quitGame(); event.accepted = true
            }
        }
    }

    Notice {   // a new console: what to do first
        visible: feed.count === 0
        anchors.centerIn: parent
        maxWidth: 1100
        emphasis: true
        text: qsTr("No games installed yet")
        detail: tab.shell ? tab.shell.firstStepLine : ""
    }

    HintBar {
        id: homeHints
        docked: !tab.ownHints
        Choreo { id: hintsEnter; target: homeHints; kinds: ["boot"]; bootDelay: 1300; distance: 30 }
        transform: [hintsEnter.shift]
        opacity: hintsEnter.fade
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 48 }
        hints: !tab.current ? [{ button: "a", text: tab.shell ? tab.shell.firstStep : "" }]
             : tab.currentRunning ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Resume") }, { button: "y", text: qsTr("Quit game") }]
             : !tab.current.installed ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Install") }]
             : [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Play") }]
    }
}

import QtQuick
import Mudos

SubPage {
    id: page
    title: qsTr("Language and region")
    category: "language"
    property var onChosen: null
    readonly property bool hasLanguages: Regional.languages.length > 1
    property string view: hasLanguages ? "" : "formats"
    property string group: ""
    // The formats go by language, hundreds of them, A to Z: LT and RT go to
    // the letter before or after.
    readonly property bool byLetter: view === "formats" && !group
    hints: [{ button: "a", text: qsTr("Select") }]
        .concat(byLetter ? [{ button: "lt", text: qsTr("Previous letter") }, { button: "rt", text: qsTr("Next letter") }] : [])
        .concat([{ button: "b", text: qsTr("Back") }])
    Keys.onPressed: (event) => {
        if (!page.byLetter || (event.key !== Buttons.lt && event.key !== Buttons.rt)) return
        list.currentIndex = page.letterFrom(list.currentIndex, event.key === Buttons.rt)
        event.accepted = true
    }
    // From row `at` to the first row of the next letter, or of this one, or of
    // the one before. Only the A to Z rows have a letter.
    function letterFrom(at, forward) {
        const rows = list.items, first = rows.findIndex(r => r.letter)
        if (first < 0) return at
        if (forward) {
            if (at < first) return first
            for (let i = at + 1; i < rows.length; i++) if (rows[i].letter !== rows[at].letter) return i
            return at
        }
        if (at <= first) return 0
        let i = at - 1
        while (i > first && rows[i - 1].letter === rows[i].letter) i--
        return i
    }
    // Ahead of the A to Z: most people find theirs without scrolling.
    readonly property var common: ["English", "French", "German", "Spanish", "Italian", "Portuguese", "Dutch", "Polish", "Japanese"]
        .filter(name => Regional.groups.indexOf(name) >= 0)
    function groupRow(name, letter) {
        return { text: name, group: name, letter: letter, action: () => page.showView("formats", name) }
    }

    function showView(next, nextGroup = "") {
        view = next
        group = nextGroup
        list.currentIndex = 0
        list.positionViewAtBeginning()
    }

    onBack: function() {
        if (page.group) {
            const was = page.group
            page.showView("formats")
            Qt.callLater(() => {
                const index = Math.max(0, list.items.findIndex(r => r.group === was))
                list.currentIndex = index
                list.positionViewAtIndex(index, ListView.Contain)
            })
        } else if (page.view && page.hasLanguages) {
            const index = page.view === "language" ? 1 : 0
            page.showView("")
            Qt.callLater(() => list.currentIndex = index)
        } else {
            return false
        }
        return true
    }

    function useFormat(id) {
        if (!Regional.setFormat(id)) {
            shell.toast(qsTr("Could not save regional formats"), "bad")
            return
        }
        if (page.onChosen) {
            const next = page.onChosen
            shell.pop()
            next()
        }
    }

    MenuList {
        id: list
        width: page.listWidth
        height: parent.height
        focus: true
        items: page.view === "language"
            ? Regional.languages.map(entry => ({
                text: entry.name, inUse: Regional.language === entry.id,
                action: () => {
                    if (Regional.setLanguage(entry.id)) page.showView("")
                    else page.shell.toast(qsTr("Could not save language"), "bad")
                }
              }))
            : page.group
            ? Regional.formats(page.group).map(entry => ({
                text: entry.name, localeId: entry.id,
                inUse: Regional.formatId === entry.id,
                action: () => page.useFormat(entry.id)
              }))
            : page.view === "formats"
            ? [{ text: qsTr("System default"), localeId: Regional.systemFormat,
                 inUse: !Regional.formatId, action: () => page.useFormat("") }]
                .concat(page.common.map(name => page.groupRow(name, "")), Regional.groups.map(name => page.groupRow(name, name.charAt(0))))
            : [{ text: qsTr("Dates and numbers"),
                 action: () => page.showView("formats") }]
                .concat(page.hasLanguages ? [{
                    text: qsTr("Language"),
                    action: () => page.showView("language")
                }] : [])
    }
}

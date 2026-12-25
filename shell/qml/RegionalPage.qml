import QtQuick
import Mudos

SubPage {
    id: page
    title: qsTr("Language and region")
    property var onChosen: null
    readonly property bool hasLanguages: Regional.languages.length > 1
    property string view: hasLanguages ? "" : "formats"
    property string group: ""
    readonly property date example: new Date(2026, 10, 23, 21, 5)
    readonly property var preview: Qt.locale(list.selected && list.selected.localeId !== undefined
                                             ? list.selected.localeId : Regional.format)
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

    aside: ({
        title: qsTr("Example"),
        about: qsTr("How the console writes dates, times and numbers."),
        facts: [
            { label: qsTr("Date"), value: Format.date(page.example, Locale.ShortFormat, page.preview) },
            { label: qsTr("Time"), value: Format.time(page.example, page.preview) },
            { label: qsTr("Number"), value: Format.number(1234.5, 2, page.preview) },
        ]
    })

    MenuList {
        id: list
        width: page.listWidth
        height: parent.height
        focus: true
        items: page.view === "language"
            ? Regional.languages.map(entry => ({
                text: entry.name, detail: Regional.language === entry.id ? qsTr("Selected") : "",
                action: () => {
                    if (Regional.setLanguage(entry.id)) page.showView("")
                    else page.shell.toast(qsTr("Could not save language"), "bad")
                }
              }))
            : page.group
            ? Regional.formats(page.group).map(entry => ({
                text: entry.name, localeId: entry.id,
                detail: Regional.formatId === entry.id ? qsTr("Selected") : "",
                action: () => page.useFormat(entry.id)
              }))
            : page.view === "formats"
            ? [{ text: qsTr("System default"), localeId: Regional.systemFormat,
                 detail: Regional.formatId ? "" : qsTr("Selected"), action: () => page.useFormat("") }]
                .concat([{ heading: qsTr("Common") }], page.common.map(name => page.groupRow(name, "")),
                        [{ heading: qsTr("All languages") }], Regional.groups.map(name => page.groupRow(name, name.charAt(0))))
            : [{ text: qsTr("Dates and numbers"), detail: Regional.formatId ? Regional.formatLabel : qsTr("System default"),
                 action: () => page.showView("formats") }]
                .concat(page.hasLanguages ? [{
                    text: qsTr("Language"),
                    detail: (Regional.languages.find(entry => entry.id === Regional.language) || {}).name || "",
                    action: () => page.showView("language")
                }] : [])
    }
}

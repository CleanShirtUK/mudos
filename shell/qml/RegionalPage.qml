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
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    function showView(next, nextGroup = "") {
        view = next
        group = nextGroup
        list.currentIndex = 0
        list.positionViewAtBeginning()
    }

    onBack: function() {
        if (page.group) {
            const index = Regional.groups.indexOf(page.group) + 1
            page.showView("formats")
            Qt.callLater(() => {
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
        } else {
            showView(hasLanguages ? "" : "formats")
        }
    }

    aside: ({
        title: qsTr("Regional formats"),
        about: qsTr("Choose how the console shows dates, times, numbers and temperatures."),
        facts: [
            { label: qsTr("Date"), value: Format.date(page.example, Locale.ShortFormat, page.preview) },
            { label: qsTr("Time"), value: Format.time(page.example, page.preview) },
            { label: qsTr("Number"), value: Format.number(1234.5, 2, page.preview) },
            { label: qsTr("Temperature"), value: Format.temperature(22, page.preview) },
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
                .concat(Regional.groups.map(label => ({
                    text: label, action: () => page.showView("formats", label)
                })))
            : [{ text: qsTr("Regional formats"), detail: Regional.formatId ? Regional.formatLabel : qsTr("System default"),
                 action: () => page.showView("formats") }]
                .concat(page.hasLanguages ? [{
                    text: qsTr("Language"),
                    detail: (Regional.languages.find(entry => entry.id === Regional.language) || {}).name || "",
                    action: () => page.showView("language")
                }] : [])
    }
}

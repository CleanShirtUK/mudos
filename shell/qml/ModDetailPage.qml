import QtQuick
import Mudos

// Read the full description, browse media and manage the selected download.
SubPage {
    id: page
    property var storePage
    property var mod: ({})
    property var detail: mod
    property bool loading: false
    property bool working: false
    property bool installing: false     // asked for; its download is about to show
    property string loadError: ""
    readonly property var installed: storePage ? storePage.profile.mods.find(entry => entry.source === mod.id) : null
    readonly property var download: storePage ? storePage.download : null
    readonly property bool compatible: detail.compatibility !== "incompatible"
    readonly property var shots: detail.screenshots && detail.screenshots.length ? detail.screenshots
                                 : detail.thumbnail ? [detail.thumbnail] : []
    property int at: 0
    property bool full: false
    readonly property string status: !compatible ? qsTr("Can't be used here")
        : installed ? (detail.version && installed.version && detail.version !== installed.version && !detail.chooseFile
                       ? qsTr("Update available") : installed.enabled ? qsTr("Installed") : qsTr("Installed, off"))
        : detail.compatibility === "unknown" ? qsTr("May not work") : ""
    readonly property bool canChange: !!storePage && !loading && !working && !storePage.busy && !download
    readonly property real gap: 48
    readonly property real rightWidth: Math.min(700, Math.round(area.width * 0.46))
    title: detail.name || mod.name || ""
    subtitle: qsTr("Mod details")
    hints: (shots.length > 1 ? [{ button: "lb", text: qsTr("Previous image") }, { button: "rb", text: qsTr("Next image") }] : [])
           .concat([{ button: "lr", text: qsTr("Description") }, { button: "a", text: qsTr("Select") },
                    { button: "b", text: qsTr("Back") }])
    onBack: () => {
        if (full) { closeFull(); return true }
        return false
    }

    function load() {
        loading = true
        loadError = ""
        Backend.call("mods.detail", { gameId: storePage.gameId, package: mod.id }, (result, error) => {
            loading = false
            if (error || !result) {
                loadError = error || qsTr("Could not load mod details.")
                return
            }
            // A provider can omit a preview or summary from its detail response.
            const merged = Object.assign({}, mod, result)
            if (!merged.screenshots || !merged.screenshots.length) merged.screenshots = mod.screenshots || []
            if (!merged.thumbnail) merged.thumbnail = mod.thumbnail || ""
            if (!merged.description) merged.description = mod.description || ""
            if (!merged.category) merged.category = mod.category || ""
            if (!merged.author) merged.author = mod.author || ""
            detail = merged
            at = Math.min(at, Math.max(0, shots.length - 1))
        })
    }

    function step(direction) {
        if (shots.length) at = (at + direction + shots.length) % shots.length
    }

    function openFull() {
        full = true
        cinema.forceActiveFocus()
    }
    function closeFull() {
        full = false
        actions.forceActiveFocus()
    }

    function install() {
        if (!detail.chooseFile) {
            confirmInstall("", "")
            return
        }
        working = true
        Backend.call("mods.files", { gameId: storePage.gameId, package: mod.id }, (files, error) => {
            working = false
            if (error || !files || !files.length) {
                shell.toast(error || qsTr("This mod can't be used here."), "bad")
                load()
                return
            }
            options.title = qsTr("Choose a download")
            options.rows = files.map(file => ({
                label: file.name,
                value: [file.version, Format.bytes(file.size)].filter(Boolean).join(", "),
                action: () => confirmInstall(file.id, file.name)
            }))
            options.show()
        })
    }

    function confirmInstall(fileId, fileName) {
        const action = installed ? qsTr("Update") : qsTr("Install")
        const message = fileName || (mod.source === "Steam Workshop" ? qsTr("It is also added to your Steam Workshop subscriptions.")
                                    : mod.source === "Fusion Fix" ? qsTr("Applies Fusion Fix to this game when you play.")
                                    : qsTr("Any other mods it needs are installed too."))
        confirm.ask(qsTr("%1 %2?").arg(action).arg(detail.name), message, action, () => {
            working = true
            installing = true
            Backend.call("mods.installPackage", { gameId: storePage.gameId, package: mod.id, fileId: fileId }, (result, error) => {
                working = false
                installing = false
                if (error) shell.toast(error, "bad")
            })
        }, false)
    }

    function uninstall() {
        const entry = installed
        if (!entry) return
        const workshop = entry.kind === "workshop"
        confirm.ask(qsTr("Uninstall %1?").arg(detail.name),
                    workshop ? qsTr("It is also removed from your Steam Workshop subscriptions.") : "", qsTr("Uninstall"), () => {
            if (workshop) storePage.call("removeWorkshop", { modId: entry.id })
            else storePage.edit(entry.id, "remove")
        })
    }

    Keys.onPressed: event => {
        if (event.key === Buttons.lb || event.key === Buttons.rb) {
            step(event.key === Buttons.lb ? -1 : 1)
            event.accepted = true
        } else if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
            if (event.key === Qt.Key_Left) description.forceActiveFocus()
            else actions.forceActiveFocus()
            event.accepted = true
        }
    }
    Component.onCompleted: { load(); actions.forceActiveFocus() }

    Glass {
        width: parent.width - page.rightWidth - page.gap
        height: parent.height
        light: true
        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusLarge
            color: "transparent"
            border.width: description.activeFocus ? 3 : 0
            border.color: Theme.accent
        }
        // Cut only between lines, never through one (docs/themes/README.md,
        // "Never clip"): it scrolls a line at a time and shows down to the last
        // line that fits.
        Item {
            id: descriptionBox
            anchors { fill: parent; margins: 32; bottomMargin: 72 }
        Item {
            width: parent.width
            height: Ui.cutAt(description.stops, description.contentY, descriptionBox.height)
            clip: true
        Flickable {
            id: description
            width: parent.width
            height: descriptionBox.height
            contentHeight: body.height
            contentWidth: width
            boundsBehavior: Flickable.StopAtBounds
            readonly property var stops: Ui.lineStops(body)
            function scroll(direction) { contentY = Ui.scrollStop(stops, contentY, direction * height * 0.55, height) }
            onMovementEnded: contentY = Ui.scrollStop(stops, contentY - 1, 1, height)
            Keys.onPressed: event => {
                if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
                    scroll(event.key === Qt.Key_Up ? -1 : 1)
                    event.accepted = true
                }
            }
            Column {
                id: body
                width: description.width
                spacing: 20
                Repeater {
                    model: [
                        { label: qsTr("Author"), value: page.detail.author },
                        { label: qsTr("Category"), value: page.detail.category },
                        { label: qsTr("Source"), value: page.detail.source },
                        { label: qsTr("Version"), value: page.detail.version },
                        { label: qsTr("Status"), value: page.status },
                    ].filter(fact => !!fact.value)
                    Text {
                        required property var modelData
                        width: body.width
                        text: qsTr("%1: %2").arg(modelData.label).arg(modelData.value)
                        textFormat: Text.PlainText
                        color: Theme.textDim
                        font.pixelSize: Theme.textSmall
                        font.family: Theme.font
                        wrapMode: Text.Wrap
                    }
                }
                Rectangle { width: parent.width; height: 1; color: Theme.fade(Theme.text, 0.2) }
                Text {
                    width: parent.width
                    text: page.detail.description || (page.loading ? qsTr("Loading…") : qsTr("No description available."))
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    lineHeight: 1.25
                    wrapMode: Text.Wrap
                }
            }
        }
        }
        }
        Text {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 32; bottomMargin: 20 }
            visible: description.contentHeight > description.height
            text: qsTr("Up and Down to read on")
            color: description.activeFocus ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
    }

    Column {
        anchors.right: parent.right
        width: page.rightWidth
        height: parent.height
        spacing: 14
        Rounded {
            id: preview
            visible: page.shots.length > 0
            width: parent.width
            height: Math.min(width * 9 / 16, parent.height * 0.43)
            Rectangle {
                anchors.fill: parent
                color: Theme.fade(Theme.background, 0.65)
                Image {
                    id: shot
                    anchors.fill: parent
                    source: page.shots[page.at] || ""
                    fillMode: Image.PreserveAspectFit
                    asynchronous: true
                    cache: true
                    sourceSize.width: Math.ceil(width)
                }
                Placeholder { anchors.fill: parent; shape: "card"; visible: shot.status === Image.Loading }
                Text {
                    anchors.centerIn: parent
                    visible: shot.status === Image.Error
                    text: qsTr("Image unavailable")
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
            }
            TapHandler { onTapped: page.openFull() }
        }
        Text {
            id: counter
            visible: page.shots.length > 1
            width: parent.width
            text: qsTr("%1 / %2").arg(Format.number(page.at + 1)).arg(Format.number(page.shots.length))
            horizontalAlignment: Text.AlignHCenter
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        MenuList {
            id: actions
            width: parent.width
            height: parent.height - (preview.visible ? preview.height + parent.spacing : 0)
                                  - (counter.visible ? counter.height + parent.spacing : 0)
            rowHeight: Theme.row
            focus: true
            items: {
                const rows = []
                if (page.loading) rows.push({ text: qsTr("Loading…"), enabled: false })
                if (page.loadError) rows.push({ text: qsTr("Try again"), subtitle: page.loadError, action: () => page.load() })
                if (page.download) rows.push({ text: qsTr("Cancel download"), subtitle: page.download.stage,
                    busy: Busy.text("job:" + page.download.id),
                    action: () => page.shell.cancelDownload(confirm, page.download) })
                if (page.compatible && (!page.installed || page.detail.chooseFile || page.detail.source === "Steam Workshop"
                        || (page.detail.version && page.detail.version !== page.installed.version))) {
                    rows.push({ text: page.detail.chooseFile ? qsTr("Choose file") : page.installed ? qsTr("Update") : qsTr("Install"),
                                busy: page.installing ? qsTr("Starting the download…") : page.working ? qsTr("Looking for its files…") : "",
                                enabled: page.canChange && !page.loadError, action: () => page.install() })
                } else if (!page.compatible) rows.push({ text: qsTr("Can't be used here"), enabled: false })
                if (page.installed) rows.push({ text: qsTr("Uninstall"), danger: true,
                    busy: page.storePage && page.installed.id === page.storePage.changing ? qsTr("Uninstalling…") : "",
                    enabled: page.canChange, action: () => page.uninstall() })
                if (page.shots.length) rows.push({ text: qsTr("View full screen"), action: () => page.openFull() })
                return rows
            }
        }
    }
    Rectangle {
        id: cinema
        parent: page
        anchors.fill: parent
        z: 50
        visible: page.full
        color: "black"
        Keys.onPressed: event => {
            if (Buttons.is(event, Buttons.b) || Buttons.is(event, Buttons.a)) page.closeFull()
            else if (event.key === Buttons.lb || event.key === Qt.Key_Left) page.step(-1)
            else if (event.key === Buttons.rb || event.key === Qt.Key_Right) page.step(1)
            event.accepted = true
        }
        Image {
            id: fullImage
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: cinemaHints.top; bottomMargin: 16 }
            source: page.full ? page.shots[page.at] || "" : ""
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            cache: true
        }
        Placeholder { anchors.fill: parent; shape: "panel"; visible: fullImage.status === Image.Loading }
        Text {
            anchors.centerIn: parent
            visible: fullImage.status === Image.Error
            text: qsTr("Image unavailable")
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        Text {
            anchors { left: parent.left; bottom: parent.bottom; margins: Theme.margin }
            visible: page.shots.length > 1
            text: counter.text
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        HintBar {
            id: cinemaHints
            areas: false
            anchors { right: parent.right; bottom: parent.bottom; margins: full ? 0 : Theme.margin }
            hints: (page.shots.length > 1 ? [{ button: "lb", text: qsTr("Previous image") }, { button: "rb", text: qsTr("Next image") }] : [])
                   .concat([{ button: "b", text: qsTr("Back") }])
        }
        TapHandler { onTapped: page.closeFull() }
    }
    OptionsSheet { id: options; parent: page; anchors.fill: parent; returnFocus: actions }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: actions }
}

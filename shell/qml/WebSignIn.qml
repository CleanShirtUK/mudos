import QtQuick
import QtWebEngine
import Mudos

// A provider's login page, operable with a controller.
//  - d-pad: Chromium spatial navigation between links and fields
//  - A on a text field: opens the on-screen keyboard; otherwise clicks
//  - X: a pointer for anything the d-pad cannot reach (left stick moves,
//    A clicks, right stick scrolls; X again or B puts it away)
//  - Y: keyboard, B: cancel (handled by the page owner)
// When the page lands on a URL matching `capture`, emits `captured` with the
// URL and the page text (some providers return the code in the body).
FocusScope {
    id: root
    property alias url: view.url
    property string capture: ""
    property bool active: false
    signal captured(string value)
    signal cancelRequested()
    property bool pointer: false
    property bool done: false
    function matches(u) { return !!root.capture && new RegExp(root.capture).test(u) }
    function finish(value) {
        if (done) return
        done = true
        root.captured(value)
    }
    readonly property bool pointerShown: pointer && active

    readonly property string focusCss:
        "*:focus{outline:4px solid #5aa9ff !important;outline-offset:3px !important;}" +
        "html{scroll-behavior:smooth}"

    onActiveChanged: Gamepad.interceptor = active ? interceptor : null
    onPointerShownChanged: Gamepad.pointerItem = pointerShown ? view : null
    Component.onDestruction: {
        if (Gamepad.interceptor === interceptor) Gamepad.interceptor = null
        if (Gamepad.pointerItem === view) Gamepad.pointerItem = null
    }

    function typeText(text) {
        view.runJavaScript("document.execCommand('insertText', false, " + JSON.stringify(text) + ")")
    }
    function deleteBack() { view.runJavaScript("document.execCommand('delete')") }

    WebEngineView {
        id: view
        anchors.fill: parent
        focus: true
        profile: WebEngineProfile { offTheRecord: true }   // tokens live with the provider backend, not here
        settings.focusOnNavigationEnabled: true
        onLoadingChanged: (info) => {
            const url = info.url.toString()
            if (info.status === WebEngineView.LoadSucceededStatus) {
                view.runJavaScript("(function(){var s=document.createElement('style');s.textContent="
                                   + JSON.stringify(root.focusCss) + ";document.head&&document.head.appendChild(s);})()")
                if (root.matches(url))
                    view.runJavaScript("document.body ? document.body.innerText : ''",
                                       (body) => root.finish(url + "\n" + (body || "")))
            } else if (info.status === WebEngineView.LoadFailedStatus && root.matches(url)) {
                root.finish(url + "\n")     // the landing page may not load at all; its URL is enough
            }
        }
        // Redirects carrying the code in the URL are enough on their own.
        onUrlChanged: {
            const u = url.toString()
            if (root.matches(u) && /[?&]code=/.test(u)) root.finish(u + "\n")
        }
        onNewWindowRequested: (request) => view.url = request.requestedUrl   // keep popups in place
    }

    // Sees controller presses before the page does.
    Item {
        id: interceptor
        visible: root.visible
        Keys.onPressed: (event) => {
            if (keyboard.visible) {
                keyboard.handle(event.key)     // the keyboard owns every button while open
                event.accepted = true
                return
            }
            if (event.key === Buttons.x && !event.isAutoRepeat) {
                root.pointer = !root.pointer; event.accepted = true; return
            }
            if (root.pointer) {
                if (event.key === Buttons.b) root.pointer = false
                else if (event.key === Buttons.a && !event.isAutoRepeat) {
                    Gamepad.pointerClick()
                    // A click on a text field brings up the keyboard.
                    view.runJavaScript("(function(){var e=document.activeElement;if(!e)return false;" +
                        "if(e.isContentEditable||e.tagName==='TEXTAREA')return true;" +
                        "return e.tagName==='INPUT'&&['text','email','password','search','tel','url','number',''].indexOf(e.type)>=0})()",
                        function (isField) { if (isField) keyboard.open() })
                }
                if (event.key !== Buttons.y) { event.accepted = true; return }
            }
            if (event.key === Buttons.b) { root.cancelRequested(); event.accepted = true; return }
            if (event.key === Buttons.y) { keyboard.open(); event.accepted = true; return }
            if (event.key === Buttons.a && !event.isAutoRepeat) {
                // On a text field A opens the keyboard; elsewhere let it click.
                event.accepted = true
                view.runJavaScript("(function(){var e=document.activeElement;if(!e)return false;" +
                    "if(e.isContentEditable)return true;if(e.tagName==='TEXTAREA')return true;" +
                    "if(e.tagName!=='INPUT')return false;" +
                    "return ['text','email','password','search','tel','url','number',''].indexOf(e.type)>=0})()",
                    function (isField) {
                        if (isField) keyboard.open()
                        else view.runJavaScript("document.activeElement && document.activeElement.click()")
                    })
            }
        }
        Keys.onReleased: (event) => { if (keyboard.visible) event.accepted = true }
    }

    // The pointer's cursor (drawn by us: there is no system cursor here).
    Item {
        visible: root.pointerShown
        x: view.x + Gamepad.pointerPos.x - 14
        y: view.y + Gamepad.pointerPos.y - 14
        z: 10
        Rectangle {
            width: 28; height: 28; radius: 14
            color: "#405aa9ff"
            border.color: "white"
            border.width: 3
        }
        Rectangle { x: 11; y: 11; width: 6; height: 6; radius: 3; color: "white" }
    }

    OnScreenKeyboard {
        id: keyboard
        visible: false
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 80 }
        function open() { visible = true }
        onTyped: (text) => root.typeText(text)
        onBackspace: root.deleteBack()
        onEnter: {
            visible = false
            view.runJavaScript("(function(){var e=document.activeElement;var f=e&&e.form;" +
                "if(f){if(f.requestSubmit)f.requestSubmit();else f.submit();}})()")
        }
        onClosed: visible = false
    }
}

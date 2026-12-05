import QtQuick
import QtWebEngine
import Mudos

// A provider's login page, operable with a controller.
//  - d-pad: Chromium spatial navigation between links and fields
//  - A on a text field: opens the on-screen keyboard; otherwise clicks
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

    readonly property string focusCss:
        "*:focus{outline:4px solid #5aa9ff !important;outline-offset:3px !important;}" +
        "html{scroll-behavior:smooth}"

    onActiveChanged: Gamepad.interceptor = active ? interceptor : null
    Component.onDestruction: if (Gamepad.interceptor === interceptor) Gamepad.interceptor = null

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
            if (info.status !== WebEngineView.LoadSucceededStatus) return
            view.runJavaScript("(function(){var s=document.createElement('style');s.textContent="
                               + JSON.stringify(root.focusCss) + ";document.head&&document.head.appendChild(s);})()")
            if (root.capture && new RegExp(root.capture).test(info.url.toString())) {
                view.runJavaScript("document.body ? document.body.innerText : ''", function (body) {
                    root.captured(info.url.toString() + "\n" + (body || ""))
                })
            }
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

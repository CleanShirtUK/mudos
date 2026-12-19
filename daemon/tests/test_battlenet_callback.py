"""Publisher web approval must outlive the browser-to-launcher callback."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "shell/assets/battlenet-callback.js"


class BattleNetCallbackTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "Qt is unavailable")
    def test_callback_completion_observer(self):
        """Execute the injected script with a deterministic mock browser."""
        subprocess.run([sys.executable, __file__, "observer"], check=True, timeout=15)

    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "Qt is unavailable")
    def test_delayed_loopback_callback_in_webengine(self):
        """Exercise Chromium's actual XHR/fetch against a local launcher fixture."""
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QTWEBENGINE_DISABLE_SANDBOX": "1",
               "QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu --host-resolver-rules=MAP account.battle.net 127.0.0.1"}
        result = subprocess.run([sys.executable, __file__, "webengine"], env=env, capture_output=True,
                                text=True, timeout=30, check=False)
        if result.returncode == 77:
            self.skipTest("Qt WebEngine or local sockets are unavailable")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def observer_fixture():
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtQml import QJSEngine

    app = QCoreApplication([])
    js = QJSEngine()
    setup = r'''
        var events = [];
        var console = {log: message => events.push(message.split("\u0001").pop())};
        var location = {protocol: "https:", hostname: "us.account.battle.net", href: "https://us.account.battle.net/login/flow/end"};
        var window = {fetch: () => Promise.resolve({ok: true})};
        var Request = function() {};
        var URL = function(raw) {
            const match = /^(https?:)\/\/([^:/]+):(\d+)(\/[^?#]*)/.exec(raw);
            if (!match) throw Error("invalid");
            [this.protocol, this.hostname, this.port, this.pathname] = match.slice(1);
        };
        var XMLHttpRequest = function() { this.status = 0; this.handlers = []; };
        XMLHttpRequest.prototype.open = function() {};
        XMLHttpRequest.prototype.send = function() {};
        XMLHttpRequest.prototype.addEventListener = function(_, fn) { this.handlers.push(fn); };
        XMLHttpRequest.prototype.complete = function(status) {
            this.status = status;
            this.handlers.splice(0).forEach(fn => fn());
        };
    '''
    result = js.evaluate(setup)
    assert not result.isError(), result.toString()
    result = js.evaluate(SCRIPT.read_text())
    assert not result.isError(), result.toString()
    result = js.evaluate(r'''
        var xhr = new XMLHttpRequest();
        xhr.open("POST", "https://localbattle.net:12345/login-callback/fixture");
        xhr.send();
        if (events.join() !== "pending") throw Error("premature callback completion");
        xhr.complete(0);
        xhr.open("POST", "http://127.0.0.1:12345/login-callback/fixture");
        xhr.send();
        if (events.join() !== "pending,failed,pending") throw Error("fallback was not observed");
        xhr.complete(200);
        xhr.open("POST", "http://127.0.0.1:12345/unrelated");
        xhr.send();
        xhr.complete(200);
        if (events.join() !== "pending,failed,pending,received") throw Error("incorrect callback state");
        "verified";
    ''')
    assert not result.isError(), result.toString()
    assert result.toString() == "verified", result.toString()
    del js, app


def webengine_fixture():
    import http.server
    import threading
    import time

    try:
        from PySide6.QtCore import QTimer, QUrl
        from PySide6.QtWebEngineCore import (
            QWebEnginePage,
            QWebEngineProfile,
            QWebEngineScript,
        )
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return 77

    requests = []

    class Listener(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            return

        def do_POST(self):
            requests.append(self.path)
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            # The completion page appears first, long before the app replies.
            time.sleep(1.5)
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "https://account.battle.net")
            self.end_headers()
            self.wfile.write(b"ok")

    try:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Listener)
    except PermissionError:
        return 77
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        app = QApplication([])
        profile = QWebEngineProfile()
        script = QWebEngineScript()
        script.setName("fixture-bnet")
        script.setSourceCode(SCRIPT.read_text())
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        profile.scripts().insert(script)
        states = []
        started = time.monotonic()

        class Page(QWebEnginePage):
            def javaScriptConsoleMessage(self, level, message, line, source):
                prefix = "\x01mudos-bnet-callback\x01"
                if message.startswith(prefix):
                    state = message[len(prefix):]
                    states.append((state, time.monotonic() - started))
                    if state == "received":
                        QTimer.singleShot(300, QApplication.instance().quit)

        page = Page(profile)
        page.setHtml(f'''<h1>Approval complete. Return to your Battle.net app.</h1>
            <script>setTimeout(() => fetch('http://127.0.0.1:{server.server_port}/login-callback/fixture',
                {{method: 'POST', body: 'fixture'}}), 1200)</script>''',
                     QUrl("https://account.battle.net/login/flow/end"))
        QTimer.singleShot(12000, app.quit)
        app.exec()
        assert requests == ["/login-callback/fixture"], requests
        assert [state for state, _ in states] == ["pending", "received"], states
        assert states[1][1] - states[0][1] >= 1.4, states
        del page, profile, app
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["observer"]:
        observer_fixture()
    elif sys.argv[1:] == ["webengine"]:
        sys.exit(webengine_fixture())
    else:
        unittest.main()

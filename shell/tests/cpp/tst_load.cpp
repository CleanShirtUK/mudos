// Loads every QML file of the shell off screen, with the shell's real types and
// a fake console service (daemon/tests/test_shell_load.py starts that and this).
// Main.qml first, as on a console; then each file on its own, given Main as its
// `shell`. A file that can't load, or a name that doesn't exist in what runs
// then, is a failure. What only a button press runs is not reached: that is
// tools/shell_fuzz.
//
// Usage: mudos-shell QML_DIR   (that folder's files must be the ones built in)
#include "artprovider.h"
#include "backend.h"
#include "boot.h"
#include "gamepad.h"
#include "gamescope.h"
#include "qrprovider.h"
#include "themes.h"

#include <QDirIterator>
#include <QElapsedTimer>
#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQmlComponent>
#include <QQuickItem>
#include <QQuickWindow>
#include <QRegularExpression>
#include <QSettings>
#include <QtWebEngineQuick/qtwebenginequickglobal.h>

#include <cstdio>

namespace {
QString s_file;                 // the one being tried
QStringList s_faults;

void fault(const QString &what) {
    const QString line = s_file + ": " + what.trimmed();
    if (!s_faults.contains(line)) s_faults << line;
}

void onMessage(QtMsgType, const QMessageLogContext &, const QString &text) {
    // Only what is wrong whatever the service answers: a TypeError may just be
    // the fake one's thin data.
    static const QRegularExpression bad(QStringLiteral(
        "ReferenceError|SyntaxError|is not a type|is not defined|is not available|non-existent property|FINAL property"
        "|Component is not ready|Cannot assign|Type .* unavailable|is not installed|Required property|is not a function"
        "|File not found|No such file or directory.*\\.qml"));
    std::fprintf(stderr, "%s\n", qPrintable(text));
    if (bad.match(text).hasMatch()) fault(text);
}

void spin(int ms) {
    QElapsedTimer t;
    t.start();
    while (t.elapsed() < ms) QCoreApplication::processEvents(QEventLoop::AllEvents, 10);
    QCoreApplication::sendPostedEvents(nullptr, QEvent::DeferredDelete);
}
}  // namespace

int main(int argc, char *argv[]) {
    QCoreApplication::setOrganizationName("mudos");
    QCoreApplication::setApplicationName("mudos-shell");
    QCoreApplication::setApplicationVersion(QStringLiteral(MUDOS_VERSION));
    QtWebEngineQuick::initialize();
    QGuiApplication app(argc, argv);
    const QDir source(app.arguments().value(1));
    qInstallMessageHandler(onMessage);
    Boot boot(false);
    Backend backend(nullptr);
    Gamepad gamepad(nullptr);
    Gamescope gamescope(nullptr);
    QQmlApplicationEngine engine;
    engine.addImageProvider("art", new ArtProvider);
    engine.addImageProvider("qr", new QrProvider);

    // First that faults are heard at all: a name Item keeps for itself (this one
    // stopped the library setup page, 2026-12-24) and one that doesn't exist.
    s_file = "self-check";
    QQmlComponent clash(&engine), unknown(&engine);
    clash.setData("import QtQuick\nItem { property bool left: false }", QUrl("qrc:/clash.qml"));
    unknown.setData("import QtQuick\nItem { width: nosuchname.width }", QUrl("qrc:/unknown.qml"));
    delete unknown.create();
    if (!clash.isError() || !s_faults.join(' ').contains("nosuchname")) {
        std::printf("FAULT the test does not notice planted faults\n");
        return 2;
    }
    s_faults.clear();

    // A console set to a theme that has gone gets the default, and says so.
    s_file = "themes";
    const QString themeKey = QStringLiteral("appearance/theme");
    for (const QString &saved : {QString(), QStringLiteral("metalheart"), QStringLiteral("aqua-glass"),
                                 QStringLiteral("crossbar"), QStringLiteral("blades"), QStringLiteral("liquid")}) {
        if (saved.isEmpty()) QSettings().remove(themeKey);
        else QSettings().setValue(themeKey, saved);
        const Themes themes;
        QStringList offered;
        for (const QVariant &t : themes.available()) offered << t.toMap().value("id").toString();
        if (offered != QStringList{"neubrutalism", "blades", "crossbar", "liquid"})
            fault("offers " + offered.join(", "));
        const QString want = offered.contains(saved) ? saved : QStringLiteral("neubrutalism");
        const QString layout = want == "neubrutalism" ? "tabs" : want == "crossbar" ? "xmb" : want;
        if (themes.current() != want || themes.tokens().value("layout").toString() != layout)
            fault(QStringLiteral("saved \"%1\" gives %2 (%3)").arg(saved, themes.current(), themes.tokens().value("layout").toString()));
        if (!themes.problems().isEmpty()) fault(want + ": " + themes.problems().join("; "));
    }
    QSettings().remove(themeKey);

    s_file = "Main.qml";
    engine.loadFromModule("Mudos", "Main");
    auto *window = engine.rootObjects().isEmpty() ? nullptr : qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
    if (!window) fault("the interface did not start");
    spin(5000);

    // What a file can't be without; `shell` where it has one.
    const QHash<QString, QVariantMap> needs{{"ButtonHint.qml", {{"button", "a"}}}, {"TreeRow.qml", {{"index", 0}}}, {"layouts/xmb/XmbRow.qml", {{"index", 0}}}};
    QStringList files;
    for (QDirIterator it(source.path(), {"*.qml"}, QDir::Files, QDirIterator::Subdirectories); it.hasNext();)
        files << source.relativeFilePath(it.next());
    files.sort();
    int tried = 0;
    for (const QString &file : std::as_const(files)) {
        s_file = file;
        ++tried;
        const QUrl url("qrc:/qt/qml/Mudos/qml/" + file);
        QQmlComponent component(&engine, url);
        if (!component.isReady()) {
            fault(component.errorString());
            continue;
        }
        if (file == "Main.qml" || !window) continue;       // runs already
        std::unique_ptr<QObject> object(component.beginCreate(engine.rootContext()));
        if (!object) {
            // A singleton is not made this way: Main has them all in use.
            if (!component.errorString().contains("singleton", Qt::CaseInsensitive)) fault(component.errorString());
            continue;
        }
        QVariantMap given = needs.value(file);
        const QMetaObject *meta = object->metaObject();
        if (meta->indexOfProperty("shell") >= 0) given["shell"] = QVariant::fromValue<QObject *>(window);
        if (meta->indexOfProperty("owner") >= 0 && !given.contains("owner"))
            given["owner"] = QVariant::fromValue<QObject *>(window->contentItem());
        component.setInitialProperties(object.get(), given);
        if (auto *item = qobject_cast<QQuickItem *>(object.get())) {
            item->setParentItem(window->contentItem());
            item->setSize(window->size());
        }
        component.completeCreate();
        if (component.isError()) fault(component.errorString());
        spin(120);
        object.reset();
        spin(1);
    }
    std::fflush(stderr);
    std::printf("tried %d files\n", tried);
    for (const QString &f : std::as_const(s_faults)) std::printf("FAULT %s\n", qPrintable(f));
    std::fflush(stdout);
    std::_Exit(s_faults.isEmpty() ? 0 : 1);     // no goodbye: pages may still wait for answers
}

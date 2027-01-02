#include "artprovider.h"
#include "backend.h"
#include "boot.h"
#include "gamepad.h"
#include "gamescope.h"
#include "qrprovider.h"
#include "regional.h"

#include <QDir>
#include <QEvent>
#include <QFile>
#include <QGuiApplication>
#include <QNetworkDiskCache>
#include <QNetworkAccessManager>
#include <QNetworkRequest>
#include <QQmlApplicationEngine>
#include <QQmlNetworkAccessManagerFactory>
#include <QQuickWindow>
#include <QStandardPaths>
#include "requestheaders.h"
#include <QtWebEngineQuick/qtwebenginequickglobal.h>

namespace {
// Artwork is fetched once and kept on disk, so the library opens instantly offline.
class PreferCacheNam : public QNetworkAccessManager {
public:
    using QNetworkAccessManager::QNetworkAccessManager;

protected:
    QNetworkReply *createRequest(Operation op, const QNetworkRequest &request,
                                 QIODevice *outgoingData = nullptr) override {
        if (op == GetOperation && !request.hasRawHeader("Cache-Control")) {
            QNetworkRequest req(request);
            req.setAttribute(QNetworkRequest::CacheLoadControlAttribute, QNetworkRequest::PreferCache);
            return QNetworkAccessManager::createRequest(op, req, outgoingData);
        }
        return QNetworkAccessManager::createRequest(op, request, outgoingData);
    }
};

class CachingNamFactory : public QQmlNetworkAccessManagerFactory {
public:
    QNetworkAccessManager *create(QObject *parent) override {
        auto *nam = new PreferCacheNam(parent);
        auto *cache = new QNetworkDiskCache(nam);
        cache->setCacheDirectory(QStandardPaths::writableLocation(QStandardPaths::CacheLocation) + "/artwork");
        cache->setMaximumCacheSize(512ll * 1024 * 1024);
        nam->setCache(cache);
        return nam;
    }
};
// Any key, click, wheel or touch counts as someone at the console, like a
// pad button (Gamepad::anyInput): the shell's idle state (Ui.ambient) wakes
// on these, not on focus changes, which models rebuilding on their own
// also cause (the XMB bar, every time the library or friends update).
class ActivityFilter : public QObject {
public:
    explicit ActivityFilter(Gamepad *pad) : m_pad(pad) {}
    bool eventFilter(QObject *receiver, QEvent *event) override {
        switch (event->type()) {
        case QEvent::KeyPress: case QEvent::MouseButtonPress: case QEvent::Wheel: case QEvent::TouchBegin:
            emit m_pad->anyInput();
            break;
        default:
            break;
        }
        return m_pad->deskInput(receiver, event);   // (a real keyboard's keys as buttons)
    }
private:
    Gamepad *m_pad;
};

}  // namespace

int main(int argc, char *argv[]) {
    QCoreApplication::setOrganizationName("mudos");
    QCoreApplication::setApplicationName("mudos-shell");
    QCoreApplication::setApplicationVersion(QStringLiteral(MUDOS_VERSION));
    // Under gamescope the shell is an X11 client; elsewhere (development) use
    // whatever the desktop offers.
    if (qEnvironmentVariableIsSet("GAMESCOPE_WAYLAND_DISPLAY")) qputenv("QT_QPA_PLATFORM", "xcb");
    // Sign-in pages are driven by the d-pad: arrows move between form fields.
    qputenv("QTWEBENGINE_CHROMIUM_FLAGS", "--enable-spatial-navigation");
    QtWebEngineQuick::initialize();
    QGuiApplication app(argc, argv);
    // --recovery: only the recovery menu, straight on the screen (no gamescope,
    // no console service), for when the console itself cannot start.
    const bool recovery = app.arguments().contains(QStringLiteral("--recovery"));
    const bool desktopMode = app.arguments().contains(QStringLiteral("--desktop"))
                             || qEnvironmentVariableIsSet("MUDOS_DESKTOP_MODE");
    if (desktopMode) {
        qputenv("MUDOS_DESKTOP_MODE", "1");
        if (!qEnvironmentVariableIsSet("MUDOS_SOCKET")) {
            const auto runtime = QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation);
            qputenv("MUDOS_SOCKET", (runtime + QStringLiteral("/mudos-desktop.sock")).toUtf8());
        }
    }
    Boot boot(recovery);
    WebCookies::finishClearing();

    // One instance of each; QML gets these through their create() factories.
    Backend backend(nullptr);
    Gamepad gamepad(nullptr);
    Gamescope gamescope(nullptr);
    QObject::connect(&gamepad, &Gamepad::pointerMotion, &gamescope, &Gamescope::fakeMotion);
    QObject::connect(&gamepad, &Gamepad::pointerButton, &gamescope, &Gamescope::fakeButton);
    QObject::connect(&gamepad, &Gamepad::pointerKey, &gamescope, &Gamescope::fakeKey);

    ActivityFilter activity(&gamepad);
    app.installEventFilter(&activity);

    CachingNamFactory namFactory;   // before the engine: it must outlive it
    QQmlApplicationEngine engine;
    engine.setUiLanguage(Regional::savedLanguage());
    engine.setNetworkAccessManagerFactory(&namFactory);
    engine.addImageProvider("art", new ArtProvider);
    engine.addImageProvider("qr", new QrProvider);
    QObject::connect(&engine, &QQmlApplicationEngine::objectCreationFailed, &app,
                     [] { QCoreApplication::exit(3); }, Qt::QueuedConnection);   // 3: the QML did not load
    if (!recovery) engine.setInitialProperties({{QStringLiteral("desktopSession"), desktopMode}});
    engine.loadFromModule("Mudos", recovery ? "RecoveryMain" : "Main");
    const int rc = app.exec();
    // Quit on purpose (SIGTERM, a restart): mudos-session does not count this
    // exit as a crash (P2-27).
    if (rc == 0 && !recovery && !desktopMode && !qEnvironmentVariableIsSet("MUDOS_READONLY")) {
        const QString state = QStandardPaths::writableLocation(QStandardPaths::GenericStateLocation) + "/mudos";
        QDir().mkpath(state);
        QFile marker(state + "/clean-exit");
        if (marker.open(QIODevice::WriteOnly)) marker.close();
    }
    return rc;
}

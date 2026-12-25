#include "backend.h"
#include "gamemodel.h"

#include <QCoreApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLoggingCategory>
#include <QProcessEnvironment>
#include <QQmlEngine>
#include <QTimer>

#include <utility>

Q_LOGGING_CATEGORY(lcBackend, "mudos.backend")

namespace {
Backend *s_instance = nullptr;

QString socketPath() {
    const auto env = QProcessEnvironment::systemEnvironment();
    if (env.contains("MUDOS_SOCKET"))
        return env.value("MUDOS_SOCKET");
    return env.value("XDG_RUNTIME_DIR") + "/mudos.sock";
}
}  // namespace

Backend *Backend::create(QQmlEngine *, QJSEngine *) {
    QQmlEngine::setObjectOwnership(s_instance, QQmlEngine::CppOwnership);
    return s_instance;
}

Backend::Backend(QObject *parent) : QObject(parent), m_games(new GameModel(this)) {
    s_instance = this;
    m_reconnect.setInterval(1000);
    m_reconnect.setSingleShot(true);
    connect(&m_reconnect, &QTimer::timeout, this, &Backend::connectToDaemon);
    m_greetAgain.setSingleShot(true);
    connect(&m_greetAgain, &QTimer::timeout, this, &Backend::greet);
    for (Reading *what : {&m_gamesRead, &m_providersRead}) what->retry.setSingleShot(true);
    connect(&m_gamesRead.retry, &QTimer::timeout, this, &Backend::reloadGames);
    connect(&m_providersRead.retry, &QTimer::timeout, this, &Backend::reloadProviders);
    connect(&m_socket, &QLocalSocket::connected, this, &Backend::onConnected);
    connect(&m_socket, &QLocalSocket::readyRead, this, &Backend::onReadyRead);
    connect(&m_socket, &QLocalSocket::disconnected, this, [this] {
        qCWarning(lcBackend) << "daemon connection lost";
        m_ready = false;
        // Fail outstanding calls so no UI waits forever.
        const auto pending = std::exchange(m_pending, {});
        for (const auto &p : pending) {
            if (p.native) p.native({}, QStringLiteral("Lost connection to the console service"));
            if (p.callback.isCallable())
                p.callback.call({QJSValue(), QJSValue(QStringLiteral("Lost connection to the console service"))});
        }
        // What was to be asked again was this connection's: the next asks afresh.
        m_greetAgain.stop();
        for (Reading *what : {&m_gamesRead, &m_providersRead}) {
            what->retry.stop();
            what->tries = 0;
        }
        emit connectedChanged();
        m_reconnect.start();
    });
    connect(&m_socket, &QLocalSocket::errorOccurred, this, [this](QLocalSocket::LocalSocketError) {
        if (m_socket.state() != QLocalSocket::ConnectedState) m_reconnect.start();
    });
    connectToDaemon();
}

Backend *Backend::instance() { return s_instance; }

void Backend::connectToDaemon() {
    if (m_socket.state() != QLocalSocket::UnconnectedState) m_socket.abort();
    m_socket.connectToServer(socketPath());
}

void Backend::onConnected() {
    qCInfo(lcBackend) << "connected to" << m_socket.serverName();
    // What the last connection left half sent: in front of the first answer it
    // made that unreadable, and the shell waited for the service for good.
    m_buffer.clear();
    greet();
}

void Backend::greet() {
    // A preview shell (MUDOS_READONLY) must not hand over its own display:
    // games would open there, not on the console.
    const bool readOnly = qEnvironmentVariableIsSet("MUDOS_READONLY");
    QVariantMap env;
    const auto sys = QProcessEnvironment::systemEnvironment();
    if (!readOnly)
        for (const auto &key : sys.keys()) env.insert(key, sys.value(key));
    // fresh: this process's first hello. After a shell crash with the Guide
    // open, the daemon thaws the game left frozen (P2-26).
    static bool s_greeted = false;
    callNative("session.hello", {{"env", env}, {"version", QCoreApplication::applicationVersion()},
                                 {"readonly", readOnly}, {"fresh", !s_greeted}},
               [this](const QJsonValue &result, const QString &err) {
                   if (!err.isEmpty()) {
                       qCWarning(lcBackend) << "greeting refused:" << err;
                       if (m_socket.state() == QLocalSocket::ConnectedState) m_greetAgain.start(2000);
                       return;
                   }
                   s_greeted = true;
                   m_ready = true;
                   m_running = previewValue("IDLE").isEmpty() ? result.toObject().value("running").toVariant() : QVariant();
                   m_jobs.clear();
                   m_jobOrder.clear();
                   for (const auto &job : result.toObject().value("jobs").toArray()) {
                       const auto map = job.toObject().toVariantMap();
                       m_jobs.insert(map.value("id").toInt(), map);
                       m_jobOrder.append(map.value("id").toInt());
                   }
                   emit runningChanged();
                   emit jobsChanged();
                   emit connectedChanged();
                   reloadAll();
               });
}

void Backend::reloadAll() {
    reloadGames();
    reloadProviders();
}

// Read a whole list. One read at a time and one retry: told to again while one
// is out, it is read once more after it. Refused (the service still busy
// starting, or a console's first boot), it is asked again: without that the
// library, or the setup's stores, stayed empty until the next restart.
void Backend::read(Reading &what, const QString &method,
                   const std::function<void(const QJsonValue &, const QString &)> &done) {
    if (what.asked) {
        what.again = true;
        return;
    }
    what.retry.stop();
    what.asked = true;
    callNative(method, {}, [this, &what, method, done](const QJsonValue &result, const QString &err) {
        what.asked = false;
        const bool again = std::exchange(what.again, false);
        done(result, err);
        if (what.asked || m_socket.state() != QLocalSocket::ConnectedState) return;
        if (err.isEmpty()) {
            what.tries = 0;
            if (again) read(what, method, done);
            return;
        }
        qCWarning(lcBackend) << method << "refused:" << err << "(attempt" << ++what.tries << ")";
        what.retry.start(what.tries < 5 ? 2000 : 10000);
    });
}

void Backend::reloadGames() {
    read(m_gamesRead, "library.list", [this](const QJsonValue &result, const QString &err) {
        if (err.isEmpty()) m_games->reset(result.toArray());
    });
}

void Backend::reloadProviders() {
    read(m_providersRead, "library.providers", [this](const QJsonValue &result, const QString &err) {
        if (!err.isEmpty()) { setProvidersError(err); return; }
        m_providers.clear();
        m_providerOrder.clear();
        for (const auto &p : result.toArray()) {
            const auto map = p.toObject().toVariantMap();
            m_providers.insert(map.value("id").toString(), map);
            m_providerOrder.append(map.value("id").toString());
        }
        setProvidersError({});
        emit providersChanged();
    });
}

void Backend::setProvidersError(const QString &error) {
    if (error.isEmpty() && m_providersError.isEmpty()) return;
    m_providersError = error;
    emit providersErrorChanged();
}

// The player's Retry. Not connected: the list is asked for again anyway once
// the console service is back (onConnected).
void Backend::retryProviders() {
    if (m_socket.state() == QLocalSocket::ConnectedState) reloadProviders();
    else setProvidersError(QStringLiteral("The console service is not running"));
}

QVariantList Backend::jobs() const {
    QVariantList list;
    for (int id : m_jobOrder) list.append(m_jobs.value(id));
    return list;
}

QVariantList Backend::providers() const {
    QVariantList list;
    for (const auto &id : m_providerOrder) list.append(m_providers.value(id));
    return list;
}

void Backend::call(const QString &method, const QVariantMap &params, const QJSValue &callback) {
    // A preview shell (MUDOS_READONLY, beside the console's own) only looks:
    // nothing it does may change the console.
    static const bool readOnly = qEnvironmentVariableIsSet("MUDOS_READONLY");
    static const QStringList looks{"framegen.status", "framegen.game", "perfoverlay.status", "perfoverlay.game",
                                   "streaming.status", "system.storage", "system.info", "system.onboarding", "library.setupStatus", "library.installState",
                                   "seed.status", "system.timezone",
                                   "system.audioStatus", "system.wifiStatus", "system.bluetoothStatus",
                                   "gamepad.profiles", "gamepad.game", "gamepad.layouts",
                                   "metadata.status", "metadata.artOptions",
                                   "companion.status", "companion.controllerPairLink", "store.home", "store.search", "store.game", "ports.detail", "ports.forGame", "ports.ready",
                                   "storage.list", "remote.status", "updates.status", "network.status", "runners.list", "runners.available", "runners.game",
                                   "compat.forGame", "tuning.forGame", "bc250.status", "handheld.status", "kyty.status",
                                   "social.overview", "social.watch", "social.open", "social.close", "social.history",
                                   "achievements.forGame", "achievements.summary", "achievements.retroStatus", "saves.status", "saves.homeStatus",
                                   "mods.status", "mods.categories", "mods.cataloguePage", "mods.detail", "mods.files"};
    const bool readsGameSettings = method == QStringLiteral("library.emulatorSettings")
                                   && params.value(QStringLiteral("action")).toString().isEmpty();
    if (readOnly && !looks.contains(method) && !readsGameSettings) {
        if (callback.isCallable())
            callback.call({QJSValue(), QJSValue(QStringLiteral("Preview: %1 is not sent").arg(method))});
        return;
    }
    const int id = m_nextId++;
    m_pending.insert(id, {callback, {}, method});
    const QJsonObject message{{"jsonrpc", "2.0"}, {"id", id}, {"method", method},
                              {"params", QJsonObject::fromVariantMap(params)}};
    if (m_socket.state() != QLocalSocket::ConnectedState) {
        m_pending.remove(id);
        if (callback.isCallable())
            callback.call({QJSValue(), QJSValue(QStringLiteral("The console service is not running"))});
        return;
    }
    m_socket.write(QJsonDocument(message).toJson(QJsonDocument::Compact) + '\n');
}

void Backend::callNative(const QString &method, const QVariantMap &params,
                         std::function<void(const QJsonValue &, const QString &)> done) {
    if (m_socket.state() != QLocalSocket::ConnectedState) {
        if (done) done({}, QStringLiteral("The console service is not running"));
        return;
    }
    const int id = m_nextId++;
    m_pending.insert(id, {QJSValue(), std::move(done), method});
    const QJsonObject message{{"jsonrpc", "2.0"}, {"id", id}, {"method", method},
                              {"params", QJsonObject::fromVariantMap(params)}};
    m_socket.write(QJsonDocument(message).toJson(QJsonDocument::Compact) + '\n');
}

void Backend::onReadyRead() {
    m_buffer += m_socket.readAll();
    qsizetype newline;
    while ((newline = m_buffer.indexOf('\n')) >= 0) {
        const QByteArray line = m_buffer.left(newline);
        m_buffer.remove(0, newline + 1);
        const auto doc = QJsonDocument::fromJson(line);
        if (!doc.isObject()) continue;
        const auto msg = doc.object();
        if (msg.contains("method")) {
            handleNotification(msg.value("method").toString(), msg.value("params"));
            continue;
        }
        const int id = msg.value("id").toInt();
        QString err = msg.value("error").toObject().value("message").toString();
        // An error without words (a bare timeout) is still one: taken for a
        // success, a failed install said "Added to downloads".
        if (err.isEmpty() && msg.contains("error")) err = QStringLiteral("The console service had a problem");
        const QJsonValue result = msg.value("result");
        // Development: MUDOS_SLOW_REPLIES=<ms> holds every reply that long, to
        // see each screen's loading state (docs/pop-in-inventory.md, "Check").
        static const int slow = qEnvironmentVariableIntValue("MUDOS_SLOW_REPLIES");
        if (slow > 0) {
            // Still waited for until then, so a connection lost meanwhile fails it.
            QTimer::singleShot(slow, this, [this, id, err, result] {
                if (m_pending.contains(id)) deliver(m_pending.take(id), result, err);
            });
            continue;
        }
        deliver(m_pending.take(id), result, err);
    }
}

void Backend::deliver(const Pending &pending, const QJsonValue &result, const QString &err) {
    {
        if (pending.native) pending.native(result, err);
        if (pending.callback.isCallable()) {
            QJSEngine *engine = qjsEngine(this);
            QJSValue jsResult = engine ? engine->toScriptValue(result.toVariant()) : QJSValue();
            QJSValue out = pending.callback.call({jsResult, err.isEmpty() ? QJSValue() : QJSValue(err)});
            if (out.isError()) {
                // The page that asked was closed before the answer came (backed
                // out of quickly): its ids resolve to null. Nothing to do then.
                const QString what = out.toString();
                if (what.contains(QLatin1String("Value is null and could not be converted to an object")))
                    qCDebug(lcBackend) << "late answer for a closed page:" << pending.method;
                else
                    qCWarning(lcBackend) << "callback error in" << pending.method << ":" << what;
            }
        }
        if (!err.isEmpty() && !pending.callback.isCallable() && !pending.native)
            emit error(err);
    }
}

void Backend::handleNotification(const QString &method, const QJsonValue &params) {
    if (method == "library.changed") {
        const auto obj = params.toObject();
        m_games->apply(obj.value("games").toArray(), obj.value("removed").toArray());
    } else if (method == "library.reset") {
        // The first library build ran quietly: take its result in one go.
        reloadGames();
    } else if (method == "game.state") {
        m_running = previewValue("IDLE").isEmpty() ? params.toVariant() : QVariant();
        emit runningChanged();
    } else if (method == "job.changed") {
        const auto map = params.toObject().toVariantMap();
        const int id = map.value("id").toInt();
        if (!m_jobs.contains(id)) m_jobOrder.append(id);
        m_jobs.insert(id, map);
        emit jobsChanged();
    } else if (method == "jobs.order") {
        // The queue reordered (moved, prioritised): follow the daemon's order;
        // jobs it no longer lists keep their place after it.
        QList<int> order;
        for (const auto &v : params.toArray()) if (m_jobs.contains(v.toInt())) order.append(v.toInt());
        for (int id : m_jobOrder) if (!order.contains(id)) order.append(id);
        m_jobOrder = order;
        emit jobsChanged();
    } else if (method == "job.cleared") {
        for (auto it = m_jobOrder.begin(); it != m_jobOrder.end();) {
            const auto state = m_jobs.value(*it).value("state").toString();
            if (state != "queued" && state != "running" && state != "paused") {
                m_jobs.remove(*it);
                it = m_jobOrder.erase(it);
            } else {
                ++it;
            }
        }
        emit jobsChanged();
    } else if (method == "provider.changed") {
        const auto map = params.toObject().toVariantMap();
        const auto id = map.value("id").toString();
        if (!m_providers.contains(id)) m_providerOrder.append(id);
        m_providers.insert(id, map);
        emit providersChanged();
    }
    emit notification(method, params.toVariant());
}

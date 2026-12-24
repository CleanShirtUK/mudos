#pragma once

#include <QSaveFile>
#include <QHash>
#include <QJSValue>
#include <QJsonValue>
#include <QLocalSocket>
#include <QObject>
#include <QQmlEngine>
#include <QTimer>

#include "gamemodel.h"

// JSON-RPC client for mudosd. Requests are fire-and-callback; notifications
// arrive as the `notification` signal and are also applied to the game model.
class Backend : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
    Q_PROPERTY(bool connected READ connected NOTIFY connectedChanged)
    Q_PROPERTY(GameModel *games READ games CONSTANT)
    Q_PROPERTY(QVariant running READ running NOTIFY runningChanged)
    Q_PROPERTY(QVariantList jobs READ jobs NOTIFY jobsChanged)
    Q_PROPERTY(QVariantList providers READ providers NOTIFY providersChanged)
    // Why the store list could not be read; empty once it has been.
    Q_PROPERTY(QString providersError READ providersError NOTIFY providersErrorChanged)

public:
    // No default argument: a default-constructible singleton would be
    // instantiated a second time by QML instead of going through create().
    explicit Backend(QObject *parent);
    static Backend *create(QQmlEngine *, QJSEngine *);
    // Its socket emits disconnected() while it is destroyed, into handlers
    // that use this half-destroyed Backend (a crash on every shell exit):
    // drop those connections first.
    ~Backend() override { m_socket.disconnect(this); m_socket.abort(); }
    static Backend *instance();

    bool connected() const { return m_socket.state() == QLocalSocket::ConnectedState && m_ready; }
    GameModel *games() const { return m_games; }
    QVariant running() const { return m_running; }
    QVariantList jobs() const;
    QVariantList providers() const;
    QString providersError() const { return m_providersError; }
    Q_INVOKABLE void retryProviders();

    // call("library.launch", {gameId: id}, function(result, error) {...})
    // The preview shell only (MUDOS_READONLY): MUDOS_PREVIEW_<name>, e.g. a
    // page to open at start, for screenshots of every view. Empty otherwise.
    Q_INVOKABLE QString previewValue(const QString &name) const {
        return qEnvironmentVariableIsSet("MUDOS_READONLY") ? qEnvironmentVariable(("MUDOS_PREVIEW_" + name).toUtf8().constData())
                                                           : QString();
    }
    // UI test probe (the chaos fuzzer): with MUDOS_STATE_PROBE=<file> set,
    // the shell writes its navigation state there as JSON whenever it
    // changes. Unset, as on every real console, it does nothing.
    Q_INVOKABLE bool probeEnabled() const { return qEnvironmentVariableIsSet("MUDOS_STATE_PROBE"); }
    Q_INVOKABLE void probe(const QString &json) const {
        const QString path = qEnvironmentVariable("MUDOS_STATE_PROBE");
        if (path.isEmpty()) return;
        QSaveFile f(path);
        if (f.open(QIODevice::WriteOnly)) { f.write(json.toUtf8()); f.commit(); }
    }
    Q_INVOKABLE void call(const QString &method, const QVariantMap &params = {},
                          const QJSValue &callback = QJSValue());
    void callNative(const QString &method, const QVariantMap &params,
                    std::function<void(const QJsonValue &, const QString &)> done = {});

signals:
    void connectedChanged();
    void runningChanged();
    void jobsChanged();
    void providersChanged();
    void providersErrorChanged();   // after each failed try too, with the same words
    void notification(const QString &method, const QVariant &params);
    void error(const QString &message);

private:
    void connectToDaemon();
    void onReadyRead();
    void onConnected();
    void handleNotification(const QString &method, const QJsonValue &params);
    void greet();
    void reloadAll();
    void reloadGames();
    void setProvidersError(const QString &error);
    void reloadProviders();
    // A list read whole: one read out at a time, and one retry of it.
    struct Reading {
        bool asked = false;
        bool again = false;     // told to read it again meanwhile
        int tries = 0;          // refused in a row
        QTimer retry;
    };
    void read(Reading &what, const QString &method,
              const std::function<void(const QJsonValue &, const QString &)> &done);

    QLocalSocket m_socket;
    QTimer m_reconnect;
    QByteArray m_buffer;
    int m_nextId = 1;
    bool m_ready = false;
    QTimer m_greetAgain;
    Reading m_gamesRead, m_providersRead;
    struct Pending {
        QJSValue callback;
        std::function<void(const QJsonValue &, const QString &)> native;
        QString method;   // for the log, when a callback throws
    };
    QHash<int, Pending> m_pending;
    void deliver(const Pending &pending, const QJsonValue &result, const QString &err);
    GameModel *m_games;
    QVariant m_running;
    QHash<int, QVariantMap> m_jobs;  // by job id, insertion order kept in m_jobOrder
    QList<int> m_jobOrder;
    QHash<QString, QVariantMap> m_providers;
    QStringList m_providerOrder;
    QString m_providersError;
};

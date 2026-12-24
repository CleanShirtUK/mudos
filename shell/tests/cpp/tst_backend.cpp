// The connection to the console service (src/backend.cpp), against a fake one.
#include "backend.h"
#include "gamemodel.h"

#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalServer>
#include <QTemporaryDir>
#include <QtTest>

class Service : public QObject {
public:
    QLocalServer server;
    QLocalSocket *client = nullptr;
    QHash<QString, int> asked;
    QHash<QString, int> refuse;      // how many times each method still fails
    QString says = "busy";           // its words for that
    QString path;

    explicit Service(const QString &p) : path(p) {
        connect(&server, &QLocalServer::newConnection, this, [this] {
            client = server.nextPendingConnection();
            connect(client, &QLocalSocket::readyRead, this, [this, c = client] {
                while (c->canReadLine()) answer(c, QJsonDocument::fromJson(c->readLine()).object());
            });
        });
        up();
    }
    void up() { QVERIFY(server.listen(path)); }
    void down() {
        server.close();
        client->flush();
        client->disconnectFromServer();
    }
    void answer(QLocalSocket *c, const QJsonObject &m) {
        const QString method = m.value("method").toString();
        ++asked[method];
        QJsonObject reply{{"jsonrpc", "2.0"}, {"id", m.value("id")}};
        if (refuse.value(method) > 0) {
            --refuse[method];
            reply["error"] = QJsonObject{{"code", -32000}, {"message", says}};
        } else if (method == "library.list") {
            reply["result"] = QJsonArray{QJsonObject{{"id", "steam:1"}, {"title", "One"}}};
        } else if (method == "library.providers") {
            reply["result"] = QJsonArray{};
        } else {
            reply["result"] = QJsonObject{};
        }
        c->write(QJsonDocument(reply).toJson(QJsonDocument::Compact) + '\n');
    }
};

class TestBackend : public QObject {
    Q_OBJECT
    QTemporaryDir dir;
private slots:
    void initTestCase() { qputenv("MUDOS_SOCKET", (dir.path() + "/s").toUtf8()); }

    // Restarted while an answer was on its way: the half line it left must not
    // spoil the first answer of the next connection.
    void halfAnAnswerThenARestart() {
        Service service(dir.path() + "/s");
        Backend backend(nullptr);
        QTRY_VERIFY(backend.connected());
        QTRY_COMPARE(backend.games()->rowCount(), 1);
        service.client->write("{\"jsonrpc\":\"2.0\",\"id\":99,\"result\":[{\"id\":\"steam:1\",\"title\":\"Half a li");
        service.down();
        QTRY_VERIFY(!backend.connected());
        service.up();
        QTRY_VERIFY(backend.connected());
        QTRY_COMPARE(service.asked.value("library.list"), 2);
    }

    // The service busy as it starts, and refusing: asked again, not given up on.
    void refusedAtFirst() {
        Service service(dir.path() + "/s");
        service.refuse = {{"session.hello", 1}, {"library.list", 2}};
        Backend backend(nullptr);
        QTRY_VERIFY(backend.connected());
        QTRY_COMPARE_WITH_TIMEOUT(backend.games()->rowCount(), 1, 10000);
        QCOMPARE(service.asked.value("session.hello"), 2);
        QCOMPARE(service.asked.value("library.list"), 3);
    }

    // An error with no words is not a success.
    void anErrorWithoutWords() {
        Service service(dir.path() + "/s");
        Backend backend(nullptr);
        QTRY_VERIFY(backend.connected());
        service.says = "";
        service.refuse["library.install"] = 1;
        QString said;
        bool answered = false;
        backend.callNative("library.install", {}, [&](const QJsonValue &, const QString &err) { answered = true; said = err; });
        QTRY_VERIFY(answered);
        QVERIFY(!said.isEmpty());
    }
};

QTEST_GUILESS_MAIN(TestBackend)
#include "tst_backend.moc"

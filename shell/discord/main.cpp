// mudos-discord: Discord's Social SDK for mudosd, as JSON lines on stdin/stdout.
//
//   mudos-discord --client-id <application id> --state <dir>
//
// The daemon signs the player in (Discord's device flow) and keeps the token in
// <dir>/token.json; this reads it, connects, and answers requests:
//   {"id": n, "op": "friends"}                      -> [{id, name, state, game, avatar}]
//   {"id": n, "op": "history", "friend": "<id>", "limit": n} -> [{mine, text, time}]
//   {"id": n, "op": "send", "friend": "<id>", "text": "..."}
//   {"id": n, "op": "presence", "game": "<title>"}  ("" clears it)
//   {"id": n, "op": "reload"}                       (token.json changed)
//   {"id": n, "op": "signOut"}
// Answers are {"id": n, "ok": true, "result": ...} or {"id": n, "ok": false, "error": "..."}.
// Events: ready, signedOut, friendsChanged, message {friend, mine, text, time},
// invite {friend, game}. Diagnostics go to stderr (the daemon's journal); the
// token never does.
#define DISCORDPP_IMPLEMENTATION
#include "discordpp.h"

#include <QCoreApplication>
#include <QDateTime>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSocketNotifier>
#include <QTimer>

#include <algorithm>
#include <cstdio>
#include <memory>
#include <unistd.h>

namespace {

std::shared_ptr<discordpp::Client> client;
uint64_t appId = 0;
QString stateDir;
bool ready = false;
QByteArray inbuf;
QTimer *friendsDebounce = nullptr;
qint64 retryAt = 0;          // when to reconnect after a failed connection (no network yet, Discord down)
int retryDelay = 5000;
bool stopped = false;        // signed out or token refused: stay disconnected

void emitLine(const QJsonObject &o) {
    const QByteArray line = QJsonDocument(o).toJson(QJsonDocument::Compact) + '\n';
    fwrite(line.constData(), 1, size_t(line.size()), stdout);
    fflush(stdout);
}
void event(const QString &name, QJsonObject o = {}) { o["event"] = name; emitLine(o); }
void answer(const QJsonValue &id, const QJsonValue &result) {
    emitLine({{"id", id}, {"ok", true}, {"result", result}});
}
void fail(const QJsonValue &id, const QString &error) {
    emitLine({{"id", id}, {"ok", false}, {"error", error}});
}
QString str(const std::string &s) { return QString::fromStdString(s); }
QString idStr(uint64_t v) { return QString::number(v); }   // ids exceed JSON's safe integers

QString stateName(discordpp::StatusType s) {
    switch (s) {
    case discordpp::StatusType::Online: return "online";
    case discordpp::StatusType::Idle:
    case discordpp::StatusType::Dnd: return "away";
    default: return "offline";
    }
}

QJsonObject friendJson(const discordpp::UserHandle &u) {
    QString game;
    if (auto a = u.GameActivity()) game = str(a->Name());
    QString state = stateName(u.Status());
    if (!game.isEmpty() && state != "offline") state = "ingame";
    return {{"id", idStr(u.Id())}, {"name", str(u.DisplayName())}, {"state", state}, {"game", game},
            {"avatar", str(u.AvatarUrl(discordpp::UserHandle::AvatarType::Png,
                                       discordpp::UserHandle::AvatarType::Png))}};
}

uint64_t me() {
    auto u = client->GetCurrentUserV2();
    return u ? u->Id() : 0;
}

QJsonObject messageJson(const discordpp::MessageHandle &m) {
    return {{"mine", m.AuthorId() == me()}, {"text", str(m.Content())},
            {"time", double(m.SentTimestamp()) / 1000.0}};
}

bool loadToken() {
    QFile f(stateDir + "/token.json");
    if (!f.open(QIODevice::ReadOnly)) return false;
    const auto token = QJsonDocument::fromJson(f.readAll()).object().value("access_token").toString();
    if (token.isEmpty()) return false;
    client->UpdateToken(discordpp::AuthorizationTokenType::Bearer, token.toStdString(),
                        [](discordpp::ClientResult r) {
        if (r.Successful()) client->Connect();
        else {
            fprintf(stderr, "token not accepted: %s\n", r.Error().c_str());
            stopped = true;
            event("signedOut");
        }
    });
    return true;
}

void handle(const QJsonObject &req) {
    const QJsonValue id = req.value("id");
    const QString op = req.value("op").toString();
    const uint64_t friendId = req.value("friend").toString().toULongLong();

    if (op == "reload") {
        ready = false;
        stopped = false;
        retryAt = 0;
        client->Disconnect();
        if (loadToken()) answer(id, true); else { answer(id, false); event("signedOut"); }
    } else if (op == "signOut") {
        ready = false;
        stopped = true;
        retryAt = 0;
        client->ClearRichPresence();
        client->Disconnect();
        answer(id, true);
    } else if (!ready) {
        fail(id, "Discord is still connecting");
    } else if (op == "friends") {
        QJsonArray out;
        for (const auto &rel : client->GetRelationships()) {
            if (rel.DiscordRelationshipType() != discordpp::RelationshipType::Friend) continue;
            if (auto u = rel.User()) out.append(friendJson(*u));
        }
        answer(id, out);
    } else if (op == "history") {
        client->GetUserMessagesWithLimit(friendId, std::clamp(req.value("limit").toInt(50), 1, 200), [id](discordpp::ClientResult r,
                                                            std::vector<discordpp::MessageHandle> msgs) {
            if (!r.Successful()) {
                // No conversation yet (never messaged through Discord's social
                // layer) is an empty history, not a failure.
                if (str(r.Error()).contains("Unknown Channel")) { answer(id, QJsonArray()); return; }
                fail(id, str(r.Error()));
                return;
            }
            QJsonArray out;
            for (const auto &m : msgs) out.append(messageJson(m));
            answer(id, out);
        });
    } else if (op == "send") {
        client->SendUserMessage(friendId, req.value("text").toString().toStdString(),
                                [id](discordpp::ClientResult r, uint64_t) {
            if (r.Successful()) answer(id, true); else fail(id, str(r.Error()));
        });
    } else if (op == "presence") {
        const QString game = req.value("game").toString();
        if (game.isEmpty()) { client->ClearRichPresence(); answer(id, true); return; }
        discordpp::Activity a;
        a.SetType(discordpp::ActivityTypes::Playing);
        a.SetDetails(("Playing " + game).toStdString());
        client->UpdateRichPresence(std::move(a), [id](discordpp::ClientResult r) {
            if (r.Successful()) answer(id, true); else fail(id, str(r.Error()));
        });
    } else {
        fail(id, "unknown op: " + op);
    }
}

void readInput() {
    char buf[4096];
    const ssize_t n = ::read(STDIN_FILENO, buf, sizeof buf);
    if (n <= 0) { QCoreApplication::quit(); return; }   // the daemon went away
    inbuf.append(buf, n);
    int nl;
    while ((nl = inbuf.indexOf('\n')) >= 0) {
        const QByteArray line = inbuf.left(nl).trimmed();
        inbuf.remove(0, nl + 1);
        if (line.isEmpty()) continue;
        const auto doc = QJsonDocument::fromJson(line);
        if (doc.isObject()) handle(doc.object());
    }
}

}  // namespace

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    const QStringList args = app.arguments();
    for (int i = 1; i + 1 < args.size(); ++i) {
        if (args[i] == "--client-id") appId = args[i + 1].toULongLong();
        if (args[i] == "--state") stateDir = args[i + 1];
    }
    if (!appId || stateDir.isEmpty()) {
        fprintf(stderr, "usage: mudos-discord --client-id <id> --state <dir>\n");
        return 2;
    }

    client = std::make_shared<discordpp::Client>();
    client->SetApplicationId(appId);
    client->AddLogCallback([](std::string message, discordpp::LoggingSeverity) {
        // Its attempts to reach a desktop Discord app (there is none) repeat
        // every few seconds: not worth the journal.
        if (message.find("rpc_manager") != std::string::npos) return;
        while (!message.empty() && (message.back() == '\n' || message.back() == '\r')) message.pop_back();
        if (!message.empty()) fprintf(stderr, "sdk: %s\n", message.c_str());
    }, discordpp::LoggingSeverity::Warning);

    friendsDebounce = new QTimer(&app);
    friendsDebounce->setSingleShot(true);
    friendsDebounce->setInterval(1500);
    QObject::connect(friendsDebounce, &QTimer::timeout, [] { if (ready) event("friendsChanged"); });
    auto friendsChanged = [] { friendsDebounce->start(); };

    client->SetStatusChangedCallback([](discordpp::Client::Status status, discordpp::Client::Error error,
                                        int32_t detail) {
        fprintf(stderr, "status %s (error %s, %d)\n", discordpp::Client::StatusToString(status).c_str(),
                discordpp::Client::ErrorToString(error).c_str(), detail);
        if (status == discordpp::Client::Status::Ready) {
            ready = true;
            retryDelay = 5000;
            retryAt = 0;
            event("ready");
        } else if (status == discordpp::Client::Status::Disconnected) {
            ready = false;
            if (error == discordpp::Client::Error::UnexpectedClose && detail == 4004) {
                stopped = true;
                event("signedOut");   // the token was refused
            } else if (!stopped && error != discordpp::Client::Error::None && !retryAt) {
                fprintf(stderr, "reconnecting in %d s\n", retryDelay / 1000);
                retryAt = QDateTime::currentMSecsSinceEpoch() + retryDelay;
                retryDelay = std::min(retryDelay * 2, 300000);
            }
        }
    });
    client->SetRelationshipCreatedCallback([friendsChanged](uint64_t, bool) { friendsChanged(); });
    client->SetRelationshipDeletedCallback([friendsChanged](uint64_t, bool) { friendsChanged(); });
    client->SetUserUpdatedCallback([friendsChanged](uint64_t) { friendsChanged(); });
    client->SetMessageCreatedCallback([](uint64_t messageId) {
        auto m = client->GetMessageHandle(messageId);
        if (!m || m->Lobby()) return;            // direct messages only
        const uint64_t mine = me();
        const uint64_t other = m->AuthorId() == mine ? m->RecipientId() : m->AuthorId();
        QJsonObject o = messageJson(*m);
        o["friend"] = idStr(other);
        event("message", o);
    });
    client->SetActivityInviteCreatedCallback([](discordpp::ActivityInvite invite) {
        QString game;
        if (auto u = client->GetUser(invite.SenderId()))
            if (auto a = u->GameActivity()) game = str(a->Name());
        event("invite", {{"friend", idStr(invite.SenderId())}, {"game", game}});
    });

    QSocketNotifier input(STDIN_FILENO, QSocketNotifier::Read);
    QObject::connect(&input, &QSocketNotifier::activated, readInput);
    QTimer pump;
    QObject::connect(&pump, &QTimer::timeout, [] {
        discordpp::RunCallbacks();
        if (retryAt && QDateTime::currentMSecsSinceEpoch() >= retryAt) {   // see the status callback
            retryAt = 0;
            if (stopped || ready) return;
            fprintf(stderr, "reconnecting\n");
            client->Disconnect();
            if (!loadToken()) { stopped = true; event("signedOut"); }
        }
    });
    pump.start(16);

    if (!loadToken()) event("signedOut");
    const int code = app.exec();
    client->Disconnect();
    for (int i = 0; i < 20; ++i) { discordpp::RunCallbacks(); usleep(10000); }
    return code;
}

#pragma once

#include <QObject>
#include <QStringList>
#include <QUrl>
#include <QVariantList>
#include <QtQml/qqmlregistration.h>
#include <memory>

// Plays the interface's sounds (Sounds.qml decides which). Everything that
// touches audio, files included, happens on a thread of its own: each call
// here only leaves a note for it and returns at once, whatever the sound
// server does. While there is no server, or it does not answer, sounds are
// dropped, never kept to be played late, and it is tried again now and then.
class SoundPlayer : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
public:
    explicit SoundPlayer(QObject *parent = nullptr);
    ~SoundPlayer() override;   // never waits long, even for a thread that is stuck

    // The files to have ready, in place of the last ones. None: no thread is
    // started, and one that runs lets go of the server.
    Q_INVOKABLE void load(const QList<QUrl> &files);
    Q_INVOKABLE void play(const QUrl &file, qreal volume, bool loop = false);
    Q_INVOKABLE void stop(const QUrl &file);
    // The server answers and this file is loaded: it would be heard now.
    Q_INVOKABLE bool ready(const QUrl &file) const;

    struct Shared;
private:
    void send(int what, const QUrl &file = {}, qreal volume = 0, bool loop = false, const QList<QUrl> &files = {});
    std::shared_ptr<Shared> m;   // the thread has its own hold on it, so it can outlive this
};

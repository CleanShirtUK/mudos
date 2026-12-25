#include "soundplayer.h"

#include <QFile>
#include <QHash>
#include <QLoggingCategory>
#include <QQmlFile>
#include <QSet>
#include <QtEndian>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <csignal>
#include <cstring>
#include <mutex>
#include <pthread.h>
#include <pulse/pulseaudio.h>
#include <thread>
#include <vector>

Q_LOGGING_CATEGORY(lcSound, "mudos.sound", QtInfoMsg)

namespace {
using Clock = std::chrono::steady_clock;
using std::chrono::milliseconds;

constexpr int Rate = 48000, Channels = 2, FrameBytes = Channels * 2;
constexpr milliseconds Late{150};          // a sound that could not start by then is not wanted any more
constexpr milliseconds Answer{3000};       // how long a server gets to answer
constexpr milliseconds Again{5000};        // and when it is tried again
constexpr milliseconds Idle{3000};         // silence before the stream pauses, so the sound card can sleep
constexpr milliseconds Quit{300};          // the longest the shell waits for the thread as it quits
constexpr int Fade = Rate / 200;           // 5 ms: a sound cut short does not click
constexpr qint64 Biggest = 16 * 1024 * 1024;

using Samples = std::vector<float>;        // stereo, 48 kHz

struct Note {
    enum What { Load, Play, Stop } what;
    QUrl file;
    float volume = 0;
    bool loop = false;
    QList<QUrl> files;
    Clock::time_point at;
};

// A WAV file as stereo at 48 kHz; empty when it cannot be read. Themes players
// make can have other rates and sizes than ours (docs/ui-sounds.md).
Samples read(const QUrl &url)
{
    QFile f(QQmlFile::urlToLocalFileOrQrc(url));
    if (!f.open(QIODevice::ReadOnly) || f.size() > Biggest) return {};
    const QByteArray d = f.read(Biggest);
    const auto *p = reinterpret_cast<const uchar *>(d.constData());
    const qsizetype size = d.size();
    if (size < 12 || memcmp(p, "RIFF", 4) || memcmp(p + 8, "WAVE", 4)) return {};
    int format = 0, channels = 0, rate = 0, bits = 0;
    for (qsizetype i = 12; i + 8 <= size;) {
        const qsizetype len = qMin<qsizetype>(qFromLittleEndian<quint32>(p + i + 4), size - i - 8);
        const uchar *c = p + i + 8;
        if (!memcmp(p + i, "fmt ", 4) && len >= 16) {
            format = qFromLittleEndian<quint16>(c);
            channels = qFromLittleEndian<quint16>(c + 2);
            rate = int(qFromLittleEndian<quint32>(c + 4));
            bits = qFromLittleEndian<quint16>(c + 14);
            if (format == 0xfffe && len >= 26) format = qFromLittleEndian<quint16>(c + 24);
        } else if (!memcmp(p + i, "data", 4)) {
            const bool pcm = format == 1 && (bits == 16 || bits == 24 || bits == 32), real = format == 3 && bits == 32;
            if ((!pcm && !real) || channels < 1 || channels > 8 || rate < 4000 || rate > 192000) return {};
            const int bytes = bits / 8;
            const qsizetype frames = len / (bytes * channels);
            const auto at = [&](qsizetype frame, int channel) -> float {
                const uchar *s = c + (frame * channels + channel) * bytes;
                float v = 0;
                if (real) v = qFromLittleEndian<float>(s);
                else if (bits == 16) v = qFromLittleEndian<qint16>(s) / 32768.f;
                else if (bits == 24) v = qint32(quint32(s[0]) << 8 | quint32(s[1]) << 16 | quint32(s[2]) << 24) / 2147483648.f;
                else v = qFromLittleEndian<qint32>(s) / 2147483648.f;
                return std::isfinite(v) ? qBound(-1.f, v, 1.f) : 0.f;
            };
            const double step = double(rate) / Rate;
            const qsizetype out = qsizetype(frames / step);
            Samples s(size_t(out * 2));
            for (qsizetype n = 0; n < out; ++n) {
                const double x = n * step;
                const qsizetype a = qsizetype(x), b = qMin(a + 1, frames - 1);
                const float t = float(x - double(a));
                for (int ch = 0; ch < 2; ++ch) {
                    const int from = channels > 1 ? ch : 0;
                    s[size_t(n * 2 + ch)] = at(a, from) * (1 - t) + at(b, from) * t;
                }
            }
            return s;
        }
        i += 8 + len + (len & 1);
    }
    return {};
}
}  // namespace

// What the interface and the thread share. The lock is only ever held to copy
// something small, never around a file or the sound server.
struct SoundPlayer::Shared {
    std::mutex lock;
    std::condition_variable changed;
    std::vector<Note> notes;
    QSet<QUrl> loaded;
    bool connected = false;
    bool started = false, quit = false, ended = false;
    pa_mainloop *loop = nullptr;           // to wake it; null while it does not run
};

namespace {
// The thread's own side of it: nothing here is seen by the interface.
class Worker {
public:
    explicit Worker(std::shared_ptr<SoundPlayer::Shared> shared) : m(std::move(shared)) {}

    void run()
    {
        loop = pa_mainloop_new();
        if (!loop) return;
        { std::lock_guard hold(m->lock); m->loop = loop; }
        while (true) {
            std::vector<Note> notes;
            {
                std::lock_guard hold(m->lock);
                if (m->quit) break;
                notes.swap(m->notes);
            }
            const bool resting = corked;
            for (const Note &n : notes) take(n);
            if (resting && !corked) mix(pa_stream_writable_size(stream));
            const auto now = Clock::now();
            if (!wanted.isEmpty()) readOne();
            if (!files.isEmpty() && !context && now >= next) open();
            else if (context && !up && now >= deadline) close("did not answer");
            if (up && !corked && voices.empty() && now - heard > Idle) pause();
            if (pa_mainloop_prepare(loop, wait()) < 0 || pa_mainloop_poll(loop) < 0 || pa_mainloop_dispatch(loop) < 0) {
                qCWarning(lcSound, "sounds stopped: the sound library's loop failed");
                break;
            }
            if (lost) close("went away");
        }
        close(nullptr);
        { std::lock_guard hold(m->lock); m->loop = nullptr; }
        pa_mainloop_free(loop);
    }

private:
    struct Voice {
        QUrl file;
        std::shared_ptr<const Samples> samples;
        float volume;
        bool loop;
        Clock::time_point asked;
        size_t at = 0;                     // frames played
        int fading = -1;                   // frames left of a fade out; -1: none
    };

    std::shared_ptr<SoundPlayer::Shared> m;
    pa_mainloop *loop = nullptr;
    pa_context *context = nullptr;
    pa_stream *stream = nullptr;
    bool up = false, corked = true, lost = false, complained = false;
    Clock::time_point next{}, deadline{}, heard{}, mixed{};
    QHash<QUrl, std::shared_ptr<const Samples>> files;
    QList<QUrl> wanted;
    std::vector<Voice> voices;

    int wait() const   // microseconds, -1: until something happens
    {
        if (lost || !wanted.isEmpty()) return 0;
        const auto until = [](Clock::time_point t) {
            const auto us = std::chrono::duration_cast<std::chrono::microseconds>(t - Clock::now()).count();
            return int(std::clamp<long long>(us + 1000, 0, 60'000'000));
        };
        if (context && !up) return until(deadline);
        if (!context) return files.isEmpty() ? -1 : until(next);
        return corked ? -1 : 500'000;
    }

    void take(const Note &n)
    {
        switch (n.what) {
        case Note::Load: {
            wanted.clear();
            decltype(files) kept;
            for (const QUrl &u : n.files) {
                if (files.contains(u)) kept.insert(u, files.value(u));
                else wanted << u;
            }
            files.swap(kept);
            { std::lock_guard hold(m->lock); const auto k = files.keys(); m->loaded = QSet<QUrl>(k.begin(), k.end()); }
            if (n.files.isEmpty()) { close(nullptr); next = {}; }
            break;
        }
        case Note::Play: {
            const auto samples = files.value(n.file);
            if (!up || !samples || samples->empty() || Clock::now() - n.at > Late) return;
            // The server stopped taking sound: what waits there is old by now.
            if (!corked && !voices.empty() && Clock::now() - mixed > Late * 2) voices.clear();
            if (voices.size() >= 16) voices.erase(voices.begin());
            voices.push_back({n.file, samples, n.volume, n.loop, n.at});
            if (corked) {
                corked = false;
                mixed = Clock::now();
                drop(pa_stream_cork(stream, 0, nullptr, nullptr));
            }
            break;
        }
        case Note::Stop:
            for (Voice &v : voices)
                if (v.file == n.file && v.fading < 0) v.fading = v.at ? Fade : 0;
            break;
        }
    }

    // One file each time round, so a press is not kept waiting for the rest.
    void readOne()
    {
        const QUrl u = wanted.takeFirst();
        const auto s = std::make_shared<const Samples>(read(u));
        if (s->empty()) { qCWarning(lcSound) << "not a sound this console can play:" << u; return; }
        files.insert(u, s);
        std::lock_guard hold(m->lock);
        m->loaded.insert(u);
    }

    void open()
    {
        deadline = Clock::now() + Answer;
        pa_proplist *about = pa_proplist_new();
        pa_proplist_sets(about, PA_PROP_APPLICATION_NAME, "Mudos");
        pa_proplist_sets(about, PA_PROP_APPLICATION_ID, "mudos-shell");
        context = pa_context_new_with_proplist(pa_mainloop_get_api(loop), "Mudos", about);
        pa_proplist_free(about);
        if (!context) { next = Clock::now() + Again; return; }
        pa_context_set_state_callback(context, [](pa_context *c, void *self) { static_cast<Worker *>(self)->contextState(c); }, this);
        if (pa_context_connect(context, nullptr, PA_CONTEXT_NOAUTOSPAWN, nullptr) < 0) close("is not there");
    }

    void contextState(pa_context *c)
    {
        const auto s = pa_context_get_state(c);
        if (s == PA_CONTEXT_FAILED || s == PA_CONTEXT_TERMINATED) { lost = true; return; }
        if (s != PA_CONTEXT_READY || stream) return;
        const pa_sample_spec spec{PA_SAMPLE_S16LE, Rate, Channels};
        stream = pa_stream_new(c, "Interface sounds", &spec, nullptr);
        if (!stream) { lost = true; return; }
        pa_stream_set_state_callback(stream, [](pa_stream *st, void *self) {
            auto *w = static_cast<Worker *>(self);
            const auto now = pa_stream_get_state(st);
            if (now == PA_STREAM_FAILED || now == PA_STREAM_TERMINATED) w->lost = true;
            else if (now == PA_STREAM_READY) w->setUp(true);
        }, this);
        pa_stream_set_write_callback(stream, [](pa_stream *, size_t bytes, void *self) { static_cast<Worker *>(self)->mix(bytes); }, this);
        pa_buffer_attr buffer;
        buffer.maxlength = buffer.minreq = buffer.fragsize = quint32(-1);
        buffer.tlength = quint32(Rate * 30 / 1000 * FrameBytes);   // 30 ms: a press sounds like it
        buffer.prebuf = 0;
        if (pa_stream_connect_playback(stream, nullptr, &buffer,
                                       pa_stream_flags_t(PA_STREAM_START_CORKED | PA_STREAM_ADJUST_LATENCY), nullptr, nullptr) < 0)
            lost = true;
    }

    void setUp(bool now)
    {
        up = now;
        if (now) { complained = false; qCInfo(lcSound, "sound server connected"); }
        std::lock_guard hold(m->lock);
        m->connected = now;
    }

    // Lets go of the server; `why`: it was its doing, and it is tried again.
    void close(const char *why)
    {
        lost = false;
        voices.clear();
        corked = true;
        setDown();
        if (stream) {
            pa_stream_set_state_callback(stream, nullptr, nullptr);
            pa_stream_set_write_callback(stream, nullptr, nullptr);
            pa_stream_disconnect(stream);
            pa_stream_unref(stream);
            stream = nullptr;
        }
        if (context) {
            pa_context_set_state_callback(context, nullptr, nullptr);
            pa_context_disconnect(context);
            pa_context_unref(context);
            context = nullptr;
        }
        if (!why) return;
        if (!complained) qCInfo(lcSound, "no sounds for now: the sound server %s", why);   // once, not every few seconds
        complained = true;
        next = Clock::now() + Again;
    }
    void setDown() { up = false; std::lock_guard hold(m->lock); m->connected = false; }

    void pause()
    {
        corked = true;
        drop(pa_stream_cork(stream, 1, nullptr, nullptr));
        drop(pa_stream_flush(stream, nullptr, nullptr));
    }
    static void drop(pa_operation *o) { if (o) pa_operation_unref(o); }

    void mix(size_t bytes)
    {
        // Paused: silence put there now would only delay the next sound.
        if (corked || bytes == size_t(-1)) return;
        const auto now = Clock::now();
        const bool stalled = now - mixed > Late * 2;
        mixed = now;
        while (bytes >= FrameBytes) {
            void *out = nullptr;
            size_t n = bytes;
            if (pa_stream_begin_write(stream, &out, &n) < 0 || !out) return;
            n -= n % FrameBytes;
            if (!n) { pa_stream_cancel_write(stream); return; }
            const size_t frames = n / FrameBytes;
            std::vector<float> sum(frames * 2, 0.f);
            std::erase_if(voices, [&](Voice &v) {
                if ((!v.at && now - v.asked > Late) || (v.at && stalled)) return true;   // too late to start, or to go on
                const Samples &s = *v.samples;
                const size_t length = s.size() / 2;
                for (size_t i = 0; i < frames; ++i) {
                    if (v.at >= length) { if (!v.loop) return true; v.at = 0; }
                    float gain = v.volume;
                    if (v.fading >= 0) { if (!v.fading) return true; gain *= float(v.fading--) / Fade; }
                    sum[i * 2] += s[v.at * 2] * gain;
                    sum[i * 2 + 1] += s[v.at * 2 + 1] * gain;
                    ++v.at;
                }
                return false;
            });
            auto *to = static_cast<qint16 *>(out);
            for (size_t i = 0; i < sum.size(); ++i) {
                if (sum[i] != 0.f) heard = now;
                to[i] = qint16(std::lrint(std::clamp(sum[i], -1.f, 1.f) * 32767.f));
            }
            if (pa_stream_write(stream, out, n, nullptr, 0, PA_SEEK_RELATIVE) < 0) return;
            bytes -= n;
        }
    }
};
}  // namespace

SoundPlayer::SoundPlayer(QObject *parent) : QObject(parent), m(std::make_shared<Shared>()) {}

SoundPlayer::~SoundPlayer()
{
    std::unique_lock hold(m->lock);
    if (!m->started) return;
    m->quit = true;
    if (m->loop) pa_mainloop_wakeup(m->loop);
    // A thread stuck in a file or the sound library is left behind: it holds
    // what it uses, and ends with the process.
    if (!m->changed.wait_for(hold, Quit, [this] { return m->ended; }))
        qCWarning(lcSound, "quitting without waiting for the sound thread, which is stuck");
}

void SoundPlayer::send(int what, const QUrl &file, qreal volume, bool loop, const QList<QUrl> &files)
{
    std::lock_guard hold(m->lock);
    // With a stuck thread notes would pile up, all of them too late by then.
    if (what != Note::Load && m->notes.size() > 32)
        std::erase_if(m->notes, [](const Note &n) { return n.what != Note::Load; });
    m->notes.push_back({Note::What(what), file, float(volume), loop, files, Clock::now()});
    if (m->loop) pa_mainloop_wakeup(m->loop);
}

void SoundPlayer::load(const QList<QUrl> &files)
{
    {
        std::lock_guard hold(m->lock);
        if (!m->started && files.isEmpty()) return;
    }
    send(Note::Load, {}, 0, false, files);
    if (m->started) return;
    m->started = true;   // only ever read and written by the interface's thread, or before this one starts
    // Signals (SIGTERM: quit) are for the interface's thread.
    sigset_t all, before;
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, &before);
    try {
        std::thread([shared = m] {
            Worker(shared).run();
            std::lock_guard hold(shared->lock);
            shared->ended = true;
            shared->changed.notify_all();
        }).detach();
    } catch (const std::system_error &) {
        qCWarning(lcSound, "no sounds: no thread for them");
        m->started = false;
    }
    pthread_sigmask(SIG_SETMASK, &before, nullptr);
}

void SoundPlayer::play(const QUrl &file, qreal volume, bool loop)
{
    if (!m->started) return;
    send(Note::Play, file, volume, loop);
}

void SoundPlayer::stop(const QUrl &file)
{
    if (!m->started) return;
    send(Note::Stop, file);
}

bool SoundPlayer::ready(const QUrl &file) const
{
    std::lock_guard hold(m->lock);
    return m->connected && m->loaded.contains(file);
}

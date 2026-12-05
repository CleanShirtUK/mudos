#pragma once

#include <QQuickImageProvider>

// image://qr/<percent-encoded text>: a crisp QR code for sign-in and pairing.
class QrProvider : public QQuickImageProvider {
public:
    QrProvider() : QQuickImageProvider(QQuickImageProvider::Image) {}
    QImage requestImage(const QString &id, QSize *size, const QSize &requested) override;
};

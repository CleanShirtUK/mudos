#include "qrprovider.h"

#include <QPainter>
#include <QUrl>
#include <qrencode.h>

QImage QrProvider::requestImage(const QString &id, QSize *size, const QSize &requested) {
    const QByteArray text = QUrl::fromPercentEncoding(id.toUtf8()).toUtf8();
    QRcode *code = QRcode_encodeString(text.constData(), 0, QR_ECLEVEL_M, QR_MODE_8, 1);
    const int side = requested.isValid() ? std::min(requested.width(), requested.height()) : 512;
    QImage image(side, side, QImage::Format_RGB32);
    image.fill(Qt::white);
    if (code) {
        // Integer module size keeps every module the same width: scanners like that.
        const int modules = code->width;
        const int scale = std::max(1, side / modules);
        const int offset = (side - modules * scale) / 2;
        QPainter p(&image);
        for (int y = 0; y < modules; ++y)
            for (int x = 0; x < modules; ++x)
                if (code->data[y * modules + x] & 1)
                    p.fillRect(offset + x * scale, offset + y * scale, scale, scale, Qt::black);
        QRcode_free(code);
    }
    if (size) *size = image.size();
    return image;
}

// HyprBro Fit: live folder previews for Dolphin (KIO thumbnail plugin, KF6/Qt6). SPDX-License-Identifier: MIT
//
// Dolphin asks this plugin (instead of the stock "directorythumbnail") for a folder's preview. We compose:
//   back layer (icon theme: hyprbro-folderlayer-back-<folder icon>)
//   -> up to 4 of the folder's newest items as fanned cards, each casting a soft shadow on what lies below
//      (images decoded small, cached freedesktop thumbnails reused, everything else as its mimetype icon)
//   -> the sandblasted plaque (folders v5): back + cards blurred, lifted toward the mask layer's color (the
//      frost tint) and refracted, only inside hyprbro-folderlayer-mask-<folder icon>
//   -> the translucent tinted glass front (hyprbro-folderlayer-front-<folder icon>) OVER the cards: it tints
//      them only where the pane covers them, and carries the plaque's cut glyph, bevel and gloss.
// Declines (Dolphin then shows the plain icon) below 48 px, for empty folders, and when the active icon theme
// has no HyprBro folder layers. CacheThumbnail=false: rendered fresh whenever Dolphin asks, so it is as live
// as Dolphin's own refresh of the item.
#include <KFileItem>
#include <KIO/ThumbnailCreator>
#include <KPluginFactory>

#include <QCryptographicHash>
#include <QDateTime>
#include <QDirIterator>
#include <QTimeZone>
#include <QFileInfo>
#include <QIcon>
#include <QImage>
#include <QImageReader>
#include <QMimeDatabase>
#include <QPainter>
#include <QPainterPath>
#include <QStandardPaths>
#include <QUrl>
#include <algorithm>
#include <cmath>
#include <vector>

namespace {

constexpr int kMaxCards = 4;
// Frosted plaque: keep in sync with fit/icons/tron.py (V5_FROST_BLUR, V5_FROST_LIFT, V5_REFRACT), 256 design grid.
constexpr qreal kFrostBlur = 6.0;
constexpr qreal kFrostLift = 0.56;  // c * (1 - lift) + frost_tint * lift; frost_tint = the mask layer's color
constexpr qreal kRefract = 2.0;
// Soft card shadows (256 grid fractions): blur sigma, offset, opacity.
constexpr qreal kShadowBlur = 1.0 / 70.0;
constexpr qreal kShadowDx = 1.0 / 110.0, kShadowDy = 1.0 / 55.0;
constexpr qreal kShadowAlpha = 0.55;
constexpr int kMaxScan = 400;            // newest readable entries considered for cards
constexpr qint64 kMaxImageBytes = 48ll * 1024 * 1024;

QString layerIcon(const QString &layer, const QString &folderIcon)
{
    const QString specific = QStringLiteral("hyprbro-folderlayer-%1-%2").arg(layer, folderIcon);
    if (QIcon::hasThemeIcon(specific))
        return specific;
    const QString generic = QStringLiteral("hyprbro-folderlayer-%1-folder").arg(layer);
    return QIcon::hasThemeIcon(generic) ? generic : QString();
}

// A cached freedesktop thumbnail that is still valid for this file (Thumb::MTime matches).
QImage cachedThumb(const QFileInfo &fi)
{
    const QByteArray uri = QUrl::fromLocalFile(fi.absoluteFilePath()).toEncoded();
    const QString name = QString::fromLatin1(QCryptographicHash::hash(uri, QCryptographicHash::Md5).toHex()) + QStringLiteral(".png");
    const QString root = QStandardPaths::writableLocation(QStandardPaths::GenericCacheLocation) + QStringLiteral("/thumbnails/");
    for (const char *tier : {"large", "x-large", "normal", "xx-large"}) {
        QImageReader r(root + QLatin1String(tier) + QLatin1Char('/') + name);
        if (!r.canRead())
            continue;
        const QString mt = r.text(QStringLiteral("Thumb::MTime"));
        if (!mt.isEmpty() && mt.toLongLong() != fi.lastModified().toSecsSinceEpoch())
            continue;
        QImage img = r.read();
        if (!img.isNull())
            return img;
    }
    return {};
}

struct Card {
    QImage image;
    bool photo = false;  // opaque picture -> gets a white print border
};

Card cardFor(const QFileInfo &fi, const QMimeDatabase &db, int box, qreal dpr)
{
    Card c;
    if (fi.isDir()) {
        c.image = QIcon::fromTheme(QStringLiteral("folder")).pixmap(QSize(box, box) / dpr, dpr).toImage();
        return c;
    }
    const QMimeType mt = db.mimeTypeForFile(fi);
    if (mt.name().startsWith(QLatin1String("image/")) && fi.size() <= kMaxImageBytes) {
        QImageReader r(fi.absoluteFilePath());
        r.setAutoTransform(true);
        const QSize sz = r.size();
        if (sz.isValid() && sz.width() > 0 && sz.height() > 0) {
            r.setScaledSize(sz.scaled(QSize(box, box), Qt::KeepAspectRatio));
            QImage img = r.read();
            if (!img.isNull()) {
                c.image = img;
                c.photo = !img.hasAlphaChannel();
                return c;
            }
        }
    }
    QImage t = cachedThumb(fi);
    if (!t.isNull()) {
        c.image = t.scaled(QSize(box, box), Qt::KeepAspectRatio, Qt::SmoothTransformation);
        c.photo = !c.image.hasAlphaChannel();
        return c;
    }
    QIcon icon = QIcon::fromTheme(mt.iconName(), QIcon::fromTheme(mt.genericIconName(), QIcon::fromTheme(QStringLiteral("unknown"))));
    c.image = icon.pixmap(QSize(box, box) / dpr, dpr).toImage();
    return c;
}

// Newest first, pictures preferred (they make the best previews), hidden entries skipped.
QList<QFileInfo> pickChildren(const QString &dir, const QMimeDatabase &db)
{
    // Match QDir::Time (newest millisecond, then case-sensitive name). Keep
    // the worst of the newest 400 at the heap root. Even empty files take
    // a slot here, just as they did before filtering the sorted list.
    struct Candidate {
        qint64 mtime;
        QFileInfo file;
    };
    auto newer = [](const Candidate &a, const Candidate &b) {
        return a.mtime != b.mtime ? a.mtime > b.mtime : a.file.fileName() < b.file.fileName();
    };
    std::vector<Candidate> recent;
    recent.reserve(kMaxScan);
    QDirIterator it(dir, QDir::Files | QDir::Dirs | QDir::NoDotAndDotDot | QDir::Readable);
    while (it.hasNext()) {
        QFileInfo fi = it.nextFileInfo();
        Candidate entry{fi.lastModified(QTimeZone::UTC).toMSecsSinceEpoch(), std::move(fi)};
        if (recent.size() == kMaxScan) {
            if (!newer(entry, recent.front()))
                continue;
            std::pop_heap(recent.begin(), recent.end(), newer);
            recent.pop_back();
        }
        recent.push_back(std::move(entry));
        std::push_heap(recent.begin(), recent.end(), newer);
    }
    std::sort_heap(recent.begin(), recent.end(), newer);
    QList<QFileInfo> pics, others, dirs;
    for (const auto &entry : recent) {
        const auto &fi = entry.file;
        if (fi.isSymLink() && !fi.exists())
            continue;
        if (fi.isDir()) {
            dirs << fi;
        } else if (fi.size() > 0) {
            (db.mimeTypeForFile(fi, QMimeDatabase::MatchExtension).name().startsWith(QLatin1String("image/")) ? pics : others) << fi;
        }
        if (pics.size() == kMaxCards)
            break;  // no older item can displace a picture
    }
    QList<QFileInfo> out;
    for (const auto *l : {&pics, &others, &dirs})
        for (const QFileInfo &fi : *l)
            if (out.size() < kMaxCards)
                out << fi;
    std::reverse(out.begin(), out.end());  // oldest at the back, newest on top
    return out;
}

// Gaussian-ish blur by down/up-sampling twice (cheap, smooth enough for frosted glass).
QImage softBlur(const QImage &src, qreal sigmaPx)
{
    const int k = std::max(2, qRound(sigmaPx * 1.4));
    QImage small = src.scaled(std::max(1, src.width() / k), std::max(1, src.height() / k), Qt::IgnoreAspectRatio,
                              Qt::SmoothTransformation);
    small = small.scaled(std::max(1, small.width() / 2), std::max(1, small.height() / 2), Qt::IgnoreAspectRatio,
                         Qt::SmoothTransformation)
                .scaled(small.size(), Qt::IgnoreAspectRatio, Qt::SmoothTransformation);
    QImage out = small.scaled(src.size(), Qt::IgnoreAspectRatio, Qt::SmoothTransformation);
    out.setDevicePixelRatio(src.devicePixelRatio());
    return out;
}

// A soft shadow of the card on whatever lies below (back plate, older cards): the card's silhouette, blurred.
void drawCardShadow(QPainter &p, const Card &c, QPointF center, qreal angleDeg, qreal ext, qreal dpr)
{
    if (c.image.isNull())
        return;
    QSizeF s = QSizeF(c.image.size()) / c.image.devicePixelRatio();
    const qreal b = c.photo ? std::max<qreal>(1.5, ext / 90.0) : 0.0;
    const int px = qRound(ext * dpr);
    QImage sh(px, px, QImage::Format_ARGB32_Premultiplied);
    sh.fill(Qt::transparent);
    sh.setDevicePixelRatio(dpr);
    {
        QPainter q(&sh);
        q.setRenderHint(QPainter::Antialiasing);
        q.translate(center + QPointF(ext * kShadowDx, ext * kShadowDy));
        q.rotate(angleDeg);
        const QRectF frame(-s.width() / 2 - b, -s.height() / 2 - b, s.width() + 2 * b, s.height() + 2 * b);
        if (c.photo || !c.image.hasAlphaChannel()) {
            q.fillRect(frame, QColor(0, 0, 0));
        } else {  // an icon card: its own silhouette
            QImage sil = c.image.convertToFormat(QImage::Format_ARGB32_Premultiplied);
            QPainter t(&sil);
            t.setCompositionMode(QPainter::CompositionMode_SourceIn);
            t.fillRect(sil.rect(), Qt::black);
            t.end();
            q.drawImage(frame, sil);
        }
    }
    sh = softBlur(sh, ext * kShadowBlur * dpr);
    p.save();
    p.setOpacity(kShadowAlpha);
    p.drawImage(QPointF(0, 0), sh);
    p.restore();
}

void drawCard(QPainter &p, const Card &c, QPointF center, qreal angleDeg, qreal ext)
{
    if (c.image.isNull())
        return;
    const qreal dpr = c.image.devicePixelRatio();
    QSizeF s = QSizeF(c.image.size()) / dpr;
    p.save();
    p.translate(center);
    p.rotate(angleDeg);
    QRectF r(-s.width() / 2, -s.height() / 2, s.width(), s.height());
    const qreal b = c.photo ? std::max<qreal>(1.5, ext / 90.0) : 0.0;  // white print border
    QRectF frame = r.adjusted(-b, -b, b, b);
    p.setPen(Qt::NoPen);
    if (c.photo) {
        p.setBrush(QColor(246, 248, 252));
        p.drawRect(frame);
    }
    p.drawImage(r, c.image);
    if (c.photo) {
        p.setPen(QPen(QColor(8, 10, 16, 200), std::max<qreal>(1.0, ext / 200.0)));
        p.setBrush(Qt::NoBrush);
        p.drawRect(frame);
    }
    p.restore();
}

// The sandblasted plaque frosts whatever is behind the front pane: blurred, shifted a little (refraction), lifted
// toward the mask layer's color (the frost tint), and only inside the mask. `canvas` holds back plate + cards; the
// front layer is drawn afterwards.
void frostThroughPlaque(QImage &canvas, const QPixmap &mask, qreal L, qreal dpr)
{
    if (mask.isNull())
        return;
    QImage frost = softBlur(canvas, kFrostBlur * L / 256.0 * dpr).convertToFormat(QImage::Format_ARGB32_Premultiplied);
    frost.setDevicePixelRatio(dpr);
    QImage layer(canvas.size(), QImage::Format_ARGB32_Premultiplied);
    layer.setDevicePixelRatio(dpr);
    layer.fill(Qt::transparent);
    QPainter q(&layer);
    const qreal r = kRefract * L / 256.0;
    q.drawImage(QPointF(r, r), frost);
    q.setCompositionMode(QPainter::CompositionMode_SourceAtop);  // c * (1 - lift) + tint * lift
    q.setOpacity(kFrostLift);
    q.drawPixmap(QRectF(0, 0, L, L), mask, QRectF());
    q.setOpacity(1.0);
    q.setCompositionMode(QPainter::CompositionMode_DestinationIn);
    q.drawPixmap(QRectF(0, 0, L, L), mask, QRectF());
    q.end();
    QPainter c(&canvas);
    c.drawImage(QPointF(0, 0), layer);
}

} // namespace

class HyprBroFolderCreator : public KIO::ThumbnailCreator
{
    Q_OBJECT
public:
    HyprBroFolderCreator(QObject *parent, const QVariantList &args)
        : KIO::ThumbnailCreator(parent, args)
    {
    }

    KIO::ThumbnailResult create(const KIO::ThumbnailRequest &request) override
    {
        const QString dir = request.url().toLocalFile();
        if (dir.isEmpty() || !QFileInfo(dir).isDir())
            return KIO::ThumbnailResult::fail();
        const qreal dpr = std::max<qreal>(1.0, request.devicePixelRatio());
        const int ext = std::min(request.targetSize().width(), request.targetSize().height());
        if (ext < qRound(48 * dpr))
            return KIO::ThumbnailResult::fail();  // small: the plain icon reads better

        const QString folderIcon = KFileItem(request.url(), QStringLiteral("inode/directory")).iconName();
        const QString back = layerIcon(QStringLiteral("back"), folderIcon);
        const QString front = layerIcon(QStringLiteral("front"), folderIcon);
        const QString mask = layerIcon(QStringLiteral("mask"), folderIcon);  // may be empty (older theme build)
        if (back.isEmpty() || front.isEmpty())
            return KIO::ThumbnailResult::fail();  // not the HyprBro theme

        QMimeDatabase db;
        const QList<QFileInfo> kids = pickChildren(dir, db);
        if (kids.isEmpty())
            return KIO::ThumbnailResult::fail();  // empty folder: plain icon

        QImage out(ext, ext, QImage::Format_ARGB32_Premultiplied);
        out.fill(Qt::transparent);
        out.setDevicePixelRatio(dpr);
        const qreal L = ext / dpr;  // logical size
        QPainter p(&out);
        p.setRenderHint(QPainter::Antialiasing);
        p.setRenderHint(QPainter::SmoothPixmapTransform);
        p.drawPixmap(QRectF(0, 0, L, L), QIcon::fromTheme(back).pixmap(QSize(L, L), dpr), QRectF());

        // the "guts": cards fan out across the glass, their tops peeking above the front pane like papers
        const int n = kids.size();
        static const qreal ang[4][4] = {{0}, {-7, 7}, {-11, 0, 11}, {-14, -5, 5, 14}};
        static const qreal xs[4][4] = {{0.5}, {0.39, 0.61}, {0.33, 0.50, 0.67}, {0.30, 0.44, 0.57, 0.70}};
        const int box = qRound(L * (n == 1 ? 0.56 : 0.46) * dpr);
        // cards stay inside the folder body (x 16..240 of the 256 design grid); they may rise into the cavity
        p.setClipRect(QRectF(L * 24 / 256, L * 58 / 256, L * 208 / 256, L * 160 / 256));
        for (int i = 0; i < n; ++i) {
            Card c = cardFor(kids[i], db, box, dpr);
            c.image.setDevicePixelRatio(dpr);
            const qreal lift = (n > 1) ? std::abs(i - (n - 1) / 2.0) * 0.025 : 0.0;
            const QPointF at(L * xs[n - 1][i], L * (0.47 + lift));
            drawCardShadow(p, c, at, ang[n - 1][i], L, dpr);
            drawCard(p, c, at, ang[n - 1][i], L);
        }
        p.setClipping(false);
        p.end();
        if (!mask.isEmpty())
            frostThroughPlaque(out, QIcon::fromTheme(mask).pixmap(QSize(L, L), dpr), L, dpr);
        p.begin(&out);
        p.setRenderHint(QPainter::SmoothPixmapTransform);
        p.drawPixmap(QRectF(0, 0, L, L), QIcon::fromTheme(front).pixmap(QSize(L, L), dpr), QRectF());
        p.end();
        return KIO::ThumbnailResult::pass(out);
    }
};

K_PLUGIN_CLASS_WITH_JSON(HyprBroFolderCreator, "hyprbrofolderthumbnail.json")

#include "hyprbrofolderthumbnail.moc"

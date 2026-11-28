// Offscreen harness: run the REAL KIO::PreviewJob (thumbnail worker, plugin selection) on directories and
// save what Dolphin would get.   previewtest SIZE DPR OUTDIR PLUGINS(comma) DIR...
// SPDX-License-Identifier: MIT
#include <KFileItem>
#include <KIO/PreviewJob>
#include <KPluginMetaData>
#include <QDir>
#include <QFileInfo>
#include <QGuiApplication>
#include <QIcon>
#include <QPixmap>
#include <QTimer>
#include <cstdio>

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 6) {
        fprintf(stderr, "usage: previewtest SIZE DPR OUTDIR PLUGINS DIR...\n");
        return 64;
    }
    const int size = QString::fromLocal8Bit(argv[1]).toInt();
    const qreal dpr = QString::fromLocal8Bit(argv[2]).toDouble();
    const QString outdir = QString::fromLocal8Bit(argv[3]);
    const QStringList plugins = QString::fromLocal8Bit(argv[4]).split(QLatin1Char(','));
    KFileItemList items;
    for (int i = 5; i < argc; ++i)
        items << KFileItem(QUrl::fromLocalFile(QFileInfo(QString::fromLocal8Bit(argv[i])).absoluteFilePath()));
    fprintf(stderr, "icon theme: %s\n", qPrintable(QIcon::themeName()));
    if (plugins.value(0) == QLatin1String("list")) {
        for (const QString &p : KIO::PreviewJob::availablePlugins())
            printf("plugin %s\n", qPrintable(p));
        for (const KPluginMetaData &md : KIO::PreviewJob::availableThumbnailerPlugins())
            if (md.mimeTypes().contains(QStringLiteral("inode/directory")))
                printf("dir-plugin %s %s\n", qPrintable(md.pluginId()), qPrintable(md.fileName()));
        return 0;
    }
    auto *job = KIO::filePreview(items, QSize(size, size), &plugins);
    job->setDevicePixelRatio(dpr);
    job->setScaleType(KIO::PreviewJob::Scaled);
    int done = 0;
    QObject::connect(job, &KIO::PreviewJob::gotPreview, [&](const KFileItem &it, const QPixmap &pm) {
        const QString f = outdir + QLatin1Char('/') + it.name() + QStringLiteral("-%1.png").arg(size);
        pm.save(f);
        printf("OK %s %dx%d -> %s\n", qPrintable(it.name()), pm.width(), pm.height(), qPrintable(f));
        ++done;
    });
    QObject::connect(job, &KIO::PreviewJob::failed, [&](const KFileItem &it) {
        printf("FAIL %s\n", qPrintable(it.name()));
        ++done;
    });
    QObject::connect(job, &KJob::result, &app, &QCoreApplication::quit);
    QTimer::singleShot(30000, &app, &QCoreApplication::quit);
    app.exec();
    return 0;
}

#!/usr/bin/env bash
# shellcheck source=tools/testguard.sh
. "$(dirname "$0")/../../tools/testguard.sh" || exit 3
# tools/testguard run bash fit/folderthumb/test-selection.sh
# Exercise the plugin's actual picker against Qt's full directory sort.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
kf=/usr/include/KF6
includes=(-I"$src" -I. -I"$kf/KIO" -I"$kf/KIOGui" -I"$kf/KIOCore" -I"$kf/KCoreAddons" -I"$kf/KService")
# shellcheck disable=SC2046
/usr/lib/qt6/moc "${includes[@]}" $(pkg-config --cflags-only-I Qt6Core) \
    "$src/hyprbrofolderthumbnail.cpp" -o hyprbrofolderthumbnail.moc
cat >check.cpp <<'CPP'
#include "hyprbrofolderthumbnail.cpp"
#include <QCoreApplication>
#include <QDebug>

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    QMimeDatabase db;
    for (int i = 1; i < argc; ++i) {
        QDir dir(QString::fromLocal8Bit(argv[i]));
        auto expected = dir.entryInfoList(QDir::Files | QDir::Dirs | QDir::NoDotAndDotDot | QDir::Readable,
                                          QDir::Time).mid(0, 400);
        expected.removeIf([](const QFileInfo &f) { return !f.isDir() && !f.size(); });
        auto rank = [&](const QFileInfo &f) {
            if (f.isDir())
                return 2;
            return db.mimeTypeForFile(f, QMimeDatabase::MatchExtension).name().startsWith("image/") ? 0 : 1;
        };
        std::stable_sort(expected.begin(), expected.end(), [&](const auto &a, const auto &b) {
            return rank(a) < rank(b);
        });
        expected = expected.mid(0, 4);
        std::reverse(expected.begin(), expected.end());
        QStringList names, want;
        for (const auto &f : pickChildren(dir.path(), db))
            names << f.fileName();
        for (const auto &f : expected)
            want << f.fileName();
        if (names != want) {
            qCritical() << dir.path() << names << "expected" << want;
            return 1;
        }
        printf("%s: %s\n", argv[i], qPrintable(names.join(", ")));
    }
}
CPP
# shellcheck disable=SC2046
g++ -std=c++20 -O2 -fPIC -Wno-deprecated-declarations "${includes[@]}" check.cpp -o check \
    -lKF6KIOGui -lKF6KIOCore -lKF6CoreAddons $(pkg-config --cflags --libs Qt6Gui Qt6Core)
python3 - <<'PY'
import os
from pathlib import Path

def add(folder, name, ms=0, content=b'x'):
    path = Path(folder, name)
    path.write_bytes(content)
    t = 1700000000000000000 + ms * 1000000
    os.utime(path, ns=(t, t))
    return path

for folder in ('empty', 'mixed', 'ties', 'boundary', 'many'):
    Path(folder).mkdir()
for name in ('z.png', 'ä.png', 'a.png', 'A.png', 'Z.png', 'Ω.png'):
    add('ties', name)
add('mixed', '.hidden.png', 100)
add('mixed', 'unreadable.png', 90).chmod(0)
add('mixed', 'old.jpg')
add('mixed', 'new.txt', 1)
Path('mixed/child').mkdir()
Path('mixed/link.png').symlink_to('old.jpg')
Path('mixed/broken.png').symlink_to('missing')
for i in range(399):
    add('boundary', f'{i}.txt', 1, b'')
add('boundary', 'a.png')
add('boundary', 'Z.png')
add('boundary', '.hidden.png', 2)
for i in range(1200):
    add('many', f'{i}.png', (i * 277) % 1200)
PY
./check empty mixed ties boundary many

#!/bin/sh
set -eu
media=/run/archiso/bootmnt/bros
disks=$(lsblk --tree --output NAME,MODEL,SIZE,FSTYPE,LABEL --exclude 7,11)
exec /usr/lib/qt6/bin/qml "$media/Preview.qml" -- "$disks"

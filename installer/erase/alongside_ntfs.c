/* Read C: through an inherited read-only regular file. No path lookup, loop
 * device, filesystem mount, recovery or write operation, even on bad input. */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <ntfs-3g/volume.h>
#include <ntfs-3g/dir.h>
#include <ntfs-3g/logfile.h>

typedef struct ntfs_device Device;
static int image, read_error;
static s64 base, size, position;

static int begin(Device *dev, int flags)
{
    if ((flags & O_ACCMODE) != O_RDONLY) {
        errno = EROFS;
        return -1;
    }
    NDevSetOpen(dev);
    NDevSetReadOnly(dev);
    return 0;
}

static int finish(Device *dev)
{
    NDevClearOpen(dev);
    return 0;
}

static s64 locate(Device *dev, s64 offset, int whence)
{
    s64 origin = whence == SEEK_SET ? 0 : whence == SEEK_CUR ? position :
                 whence == SEEK_END ? size : -1;
    if (origin < 0 || offset < -origin || offset > size - origin) {
        errno = EINVAL;
        return -1;
    }
    return position = origin + offset;
}

static s64 fetch(Device *dev, void *buf, s64 count, s64 offset)
{
    if (offset < 0 || offset > size || count < 0 || count > size - offset) {
        read_error = 1;
        errno = EIO;
        return -1;
    }
    s64 n = pread(image, buf, count, base + offset);
    if (n != count)
        read_error = 1;
    return n;
}

static s64 sequential(Device *dev, void *buf, s64 count)
{
    s64 n = fetch(dev, buf, count, position);
    if (n > 0)
        position += n;
    return n;
}

static int describe(Device *dev, struct stat *st)
{
    if (fstat(image, st))
        return -1;
    st->st_size = size;
    return 0;
}

static s64 deny_at(Device *dev, const void *buf, s64 count, s64 offset)
{
    errno = EROFS;
    return -1;
}

static s64 deny(Device *dev, const void *buf, s64 count)
{
    return deny_at(dev, buf, count, 0);
}

static int unsupported(Device *dev, unsigned long request, void *arg)
{
    errno = ENOTTY;
    return -1;
}

static int flush(Device *dev) { return 0; }

static struct ntfs_device_operations operations = {
    .open = begin, .close = finish, .seek = locate, .read = sequential,
    .pread = fetch, .write = deny, .pwrite = deny_at, .stat = describe,
    .ioctl = unsupported, .sync = flush
};

/* The volume dirty bit can be clear while the transaction log still
 * requires Windows recovery. Never replay or empty the log here. */
static int clean_log(ntfs_volume *vol)
{
    ntfs_inode *log = ntfs_inode_open(vol, FILE_LogFile);
    if (!log)
        return 0;
    ntfs_attr *data = ntfs_attr_open(log, AT_DATA, AT_UNNAMED, 0);
    int clean = 0;
    if (data) {
        RESTART_PAGE_HEADER *page = NULL;
        clean = ntfs_check_logfile(data, &page) && ntfs_is_logfile_clean(data, page);
        free(page);
        ntfs_attr_close(data);
    }
    return !ntfs_inode_close(log) && clean;
}

static int check(ntfs_volume *vol)
{
    if (ntfs_set_ignore_case(vol))
        return 1;
    errno = 0;
    ntfs_inode *file = ntfs_pathname_to_inode(vol, NULL, "/hiberfil.sys");
    if (!file)
        return errno == ENOENT ? 0 : 1;
    /* Unknown signatures and truncated pages also block. */
    ntfs_attr *data = ntfs_attr_open(file, AT_DATA, AT_UNNAMED, 0);
    int result = 1;
    if (data) {
        unsigned char page[4096];
        if (ntfs_attr_pread(data, 0, sizeof page, page) == sizeof page)
            result = memcmp(page, (unsigned char[4096]){0}, sizeof page) ? 2 : 0;
        ntfs_attr_close(data);
    }
    return ntfs_inode_close(file) ? 1 : result;
}

int main(int argc, char **argv)
{
    struct stat st;
    if (argc != 4)
        return 1;
    image = atoi(argv[1]);
    base = strtoll(argv[2], NULL, 10);
    size = strtoll(argv[3], NULL, 10);
    if (fstat(image, &st) || !S_ISREG(st.st_mode) ||
        (fcntl(image, F_GETFL) & O_ACCMODE) != O_RDONLY ||
        base < 0 || size <= 0 || size > st.st_size || base > st.st_size - size)
        return 1;
    Device *dev = ntfs_device_alloc("Windows.img", 0, &operations, NULL);
    if (!dev)
        return 1;
    ntfs_volume *vol = ntfs_device_mount(dev, NTFS_MNT_RDONLY | NTFS_MNT_FORENSIC);
    if (!vol)
        return 1;
    int result = check(vol);
    if ((vol->flags & (VOLUME_IS_DIRTY | VOLUME_CHKDSK_UNDERWAY | VOLUME_MODIFIED_BY_CHKDSK))
        || !clean_log(vol) || read_error)
        result = 1;
    return ntfs_umount(vol, 0) ? 1 : result;
}

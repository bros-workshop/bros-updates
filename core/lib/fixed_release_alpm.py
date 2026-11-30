"""A locked, repository-free libalpm file transaction (libalpm 16)."""
import ctypes as C
import stat

from fixed_release_adopter import identity, inventory

P = C.c_void_p
S = C.c_char_p
I = C.c_int


class Node(C.Structure):
    pass


Link = C.POINTER(Node)
Node._fields_ = [("data", P), ("prev", Link), ("next", Link)]


class File(C.Structure):
    _fields_ = [("name", S), ("size", C.c_long), ("mode", C.c_uint)]


class FileList(C.Structure):
    _fields_ = [("count", C.c_size_t), ("files", C.POINTER(File))]


class Conflict(C.Structure):
    _fields_ = [("first", P), ("second", P), ("reason", P)]


class Question(C.Structure):
    _fields_ = [("type", I), ("answer", I), ("conflict", C.POINTER(Conflict))]


LogCallback = C.CFUNCTYPE(None, P, I, S, P)
QuestionCallback = C.CFUNCTYPE(None, P, C.POINTER(Question))
DBONLY = 1 << 6
NOHOOKS = 1 << 7
NOSCRIPTLET = 1 << 10
QUESTION_REPLACE = 1 << 1
QUESTION_CONFLICT = 1 << 2
FROZEN_SIGLEVEL = (1 << 0) | (1 << 10) | (1 << 11)

SIGNATURES = {
    "initialize": (P, S, S, C.POINTER(I)),
    "release": (I, P),
    "errno": (I, P),
    "strerror": (S, I),
    "option_set_logcb": (I, P, LogCallback, P),
    "option_add_cachedir": (I, P, S),
    "option_add_architecture": (I, P, S),
    "option_set_questioncb": (I, P, QuestionCallback, P),
    "option_set_checkspace": (I, P, I),
    "option_set_logfile": (I, P, S),
    "get_localdb": (P, P),
    "register_syncdb": (P, P, S, I),
    "sync_sysupgrade": (I, P, I),
    "db_get_pkgcache": (Link, P),
    "pkg_load": (I, P, S, I, I, C.POINTER(P)),
    "pkg_free": (I, P),
    "pkg_get_name": (S, P),
    "pkg_get_version": (S, P),
    "pkg_get_arch": (S, P),
    "pkg_get_files": (C.POINTER(FileList), P),
    "pkg_get_backup": (Link, P),
    "pkg_has_scriptlet": (I, P),
    "add_pkg": (I, P, P),
    "trans_init": (I, P, I),
    "trans_prepare": (I, P, C.POINTER(Link)),
    "trans_get_add": (Link, P),
    "trans_get_remove": (Link, P),
    "trans_commit": (I, P, C.POINTER(Link)),
    "trans_release": (I, P),
}

# The exact shell footprint is covered by the signed payload. This additional
# boundary keeps even signed packages away from boot and system policy paths.
SHELL_FILES = {
    "usr/bin/noctalia", "etc/pam.d/noctalia", "usr/lib/noctalia-pam-helper",
    "usr/share/bash-completion/completions/noctalia",
    "usr/share/fish/vendor_completions.d/noctalia.fish",
    "usr/share/zsh/site-functions/_noctalia",
    "usr/share/wayland-sessions/noctalia.desktop",
    "usr/share/applications/noctalia.desktop",
    "usr/share/applications/dev.noctalia.Noctalia.desktop",
    "usr/share/applications/dev.noctalia.Noctalia.Annotator.desktop",
    "usr/share/icons/hicolor/scalable/apps/noctalia.svg",
    "usr/share/dbus-1/services/org.noctalia.Noctalia.service",
}
SHELL_TREES = (
    "usr/lib/noctalia/", "usr/share/noctalia/", "usr/share/doc/noctalia/",
    "usr/share/licenses/noctalia/", "usr/share/licenses/bros-qoopa/",
)


def linked(node):
    while node:
        yield node.contents.data
        node = node.contents.next


class Transaction:
    def __init__(self, root, db, logfile, *, db_only=False, frozen_repos=()):
        self.root = root
        self.db = db
        self.logfile = logfile
        self.db_only = db_only
        self.frozen_repos = frozen_repos
        self.replacement_offered = False
        library = C.CDLL("/usr/lib/libalpm.so.16")
        self.format_log = C.CDLL(None).vsnprintf
        self.format_log.argtypes = (P, C.c_size_t, S, P)
        self.format_log.restype = I
        self.logs = []
        for name, (result, *args) in SIGNATURES.items():
            function = getattr(library, "alpm_" + name)
            function.restype = result
            function.argtypes = args
            setattr(self, name, function)

    def checked(self, operation, *args):
        if operation(self.handle, *args) != 0:
            detail = self.strerror(self.errno(self.handle)).decode()
            raise ValueError(f"{operation.__name__}: {detail}. " + " ".join(self.logs[-4:]))

    def __enter__(self):
        error = I()
        self.handle = self.initialize(bytes(self.root), bytes(self.db), C.byref(error))
        if not self.handle:
            raise ValueError(self.strerror(error.value).decode())
        try:
            self.log_callback = LogCallback(self.log)
            self.checked(self.option_set_logcb, self.log_callback, None)
            self.checked(self.option_add_cachedir, bytes(self.logfile.parent))
            self.checked(self.option_add_architecture, b"x86_64")
            self.checked(self.option_set_checkspace, int(not self.db_only))
            self.checked(self.option_set_logfile, bytes(self.logfile))
            self.callback = QuestionCallback(self.answer)
            self.checked(self.option_set_questioncb, self.callback, None)
            for repo, expected in self.frozen_repos:
                database = self.register_syncdb(self.handle, repo.encode(), FROZEN_SIGLEVEL)
                if not database:
                    detail = self.strerror(self.errno(self.handle)).decode()
                    raise ValueError(f"Cannot load frozen solver DB {repo}: {detail}")
                actual = inventory([self.row(pkg) for pkg in linked(self.db_get_pkgcache(database))])
                if actual != expected:
                    raise ValueError(f"Pacman did not read the authorized package set in {repo}.")
            flags = NOHOOKS | NOSCRIPTLET
            if self.db_only:
                flags |= DBONLY
            self.checked(self.trans_init, flags)
        except BaseException:
            self.release(self.handle)
            raise
        return self

    def __exit__(self, *_):
        self.trans_release(self.handle)
        self.release(self.handle)

    def log(self, _, level, message, arguments):
        if level in (1, 2):
            buffer = C.create_string_buffer(1024)
            self.format_log(buffer, len(buffer), message, arguments)
            self.logs.append(buffer.value.decode(errors="replace").strip())

    def answer(self, _, question):
        request = question.contents
        request.answer = 0
        if request.type == QUESTION_REPLACE:
            self.replacement_offered = True
        if request.type == QUESTION_CONFLICT:
            conflict = request.conflict.contents
            request.answer = (self.pkg_get_name(conflict.first) == b"bros-qoopa"
                              and self.pkg_get_name(conflict.second) == b"noctalia")

    def row(self, package):
        values = (self.pkg_get_name(package), self.pkg_get_version(package), self.pkg_get_arch(package))
        row = dict(zip(("name", "version", "arch"),
                       (value.decode() if value else None for value in values)))
        identity(row)
        return row

    def read_local(self, handle):
        return [self.row(pkg) for pkg in linked(self.db_get_pkgcache(self.get_localdb(handle)))]

    def installed(self):
        return self.read_local(self.handle)

    def installed_from_disk(self):
        # Read through a fresh handle while this transaction still owns db.lck.
        error = I()
        handle = self.initialize(bytes(self.root), bytes(self.db), C.byref(error))
        if not handle:
            raise ValueError(self.strerror(error.value).decode())
        try:
            return self.read_local(handle)
        finally:
            self.release(handle)

    def check_paths(self, package, *, incoming):
        if self.pkg_has_scriptlet(package) or self.pkg_get_backup(package):
            raise ValueError("Shell packages may not carry scriptlets or pacman backup files.")
        listing = self.pkg_get_files(package).contents
        paths = [member.name.decode() for member in listing.files[:listing.count]]
        if "usr/bin/noctalia" not in paths:
            raise ValueError("Shell package file list is missing usr/bin/noctalia.")
        for path, member in zip(paths, listing.files[:listing.count]):
            parts = path.rstrip("/").split("/")
            directory = stat.S_ISDIR(member.mode) if incoming else path.endswith("/")
            allowed = path in SHELL_FILES or path.startswith(SHELL_TREES)
            if directory:
                allowed |= any(item.startswith(path) for item in (*SHELL_TREES, *SHELL_FILES))
            if (not allowed or any(part in {"", ".", ".."} for part in parts)
                    or (incoming and not (directory or stat.S_ISREG(member.mode)))):
                raise ValueError(f"Shell package path is outside the authorized footprint: {path}")
            current = self.root
            for part in parts if directory else parts[:-1]:
                current /= part
                try:
                    metadata = current.lstat()
                except FileNotFoundError:
                    break
                if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != self.root.stat().st_uid
                        or metadata.st_mode & 0o022):
                    raise ValueError(f"Unsafe package parent directory: {current}")
        return paths

    def prepare(self, payload, artifact):
        package = P()
        # This handle has zero registered sync databases. SigLevel=0 applies
        # only to this already SSH-authorized, digest-checked private archive.
        self.checked(self.pkg_load, bytes(payload), 1, 0, C.byref(package))
        try:
            wanted = {key: artifact[key] for key in ("name", "version", "arch")}
            if self.row(package) != wanted:
                raise ValueError("Qoopa .PKGINFO differs from the signed identity.")
            self.incoming_paths = self.check_paths(package, incoming=True)
            self.checked(self.add_pkg, package)
        except BaseException:
            self.pkg_free(package)
            raise
        self.checked(self.trans_prepare, C.byref(Link()))
        additions = [self.row(pkg) for pkg in linked(self.trans_get_add(self.handle))]
        removals = []
        self.outgoing_paths = []
        for removed in linked(self.trans_get_remove(self.handle)):
            row = self.row(removed)
            removals.append(row["name"])
            self.outgoing_paths.extend(self.check_paths(removed, incoming=False))
        return additions, removals

    def check_frozen_upgrade(self):
        # Called only against a copy of the projected local DB, with the new
        # sync databases pre-seeded and without setting a server of any kind.
        self.checked(self.sync_sysupgrade, 0)
        if self.replacement_offered or self.trans_get_add(self.handle) or self.trans_get_remove(self.handle):
            raise ValueError("Frozen sync databases offer an unapproved system upgrade or replacement.")

    def apply(self):
        self.checked(self.trans_commit, C.byref(Link()))

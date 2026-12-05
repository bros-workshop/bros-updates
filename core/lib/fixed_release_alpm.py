"""A locked, repository-free libalpm file transaction (libalpm 16)."""
import ctypes as C
from functools import cache
import posixpath
import stat
import tarfile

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


class MissingDependency(C.Structure):
    _fields_ = [("target", S), ("dependency", P), ("causing_package", S)]


class BlockedDependencies(ValueError):
    def __init__(self, targets, removals):
        names = sorted({name for target in targets for name in target if name})
        affected = ", ".join(names) or "the signed package set"
        super().__init__(f"BrOS could not prepare dependencies for {affected}. The system was left unchanged.")
        self.targets = targets
        self.removals = removals


LogCallback = C.CFUNCTYPE(None, P, I, S, P)
QuestionCallback = C.CFUNCTYPE(None, P, C.POINTER(Question))
DBONLY = 1 << 6
NOHOOKS = 1 << 7
NOSCRIPTLET = 1 << 10
QUESTION_REPLACE = 1 << 1
QUESTION_CONFLICT = 1 << 2
UNSATISFIED_DEPS = 45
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
    "db_get_pkg": (P, P, S),
    "pkg_load": (I, P, S, I, I, C.POINTER(P)),
    "pkg_free": (I, P),
    "pkg_get_name": (S, P),
    "pkg_get_version": (S, P),
    "pkg_get_arch": (S, P),
    "pkg_get_db": (P, P),
    "pkg_get_provides": (Link, P),
    "pkg_get_replaces": (Link, P),
    "dep_compute_string": (P, P),
    "pkg_get_files": (C.POINTER(FileList), P),
    "pkg_get_backup": (Link, P),
    "pkg_has_scriptlet": (I, P),
    "add_pkg": (I, P, P),
    "remove_pkg": (I, P, P),
    "trans_init": (I, P, I),
    "trans_prepare": (I, P, C.POINTER(Link)),
    "trans_get_add": (Link, P),
    "trans_get_remove": (Link, P),
    "trans_commit": (I, P, C.POINTER(Link)),
    "trans_release": (I, P),
    "depmissing_free": (None, P),
    "list_free": (None, Link),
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
    "usr/share/icons/hicolor/scalable/apps/bros-qoopa.svg",
    "usr/share/icons/hicolor/symbolic/apps/bros-qoopa-symbolic.svg",
    "usr/share/dbus-1/services/org.noctalia.Noctalia.service",
}
SHELL_TREES = (
    "usr/lib/noctalia/", "usr/share/noctalia/", "usr/share/doc/noctalia/",
    "usr/share/licenses/noctalia/", "usr/share/licenses/bros-qoopa/",
)


PACKAGE_SYSTEM_PATHS = {
    "hyprland": ("usr/lib/systemd/user/hyprland-session.target",),
    "flatpak": (
        "etc/profile.d/flatpak-bindir.sh", "etc/profile.d/flatpak.csh", "etc/profile.d/flatpak.sh",
        "usr/lib/systemd/system-environment-generators/60-flatpak-system-only",
        "usr/lib/systemd/system/flatpak-system-helper.service",
        "usr/lib/systemd/user-environment-generators/60-flatpak",
        "usr/lib/systemd/user/flatpak-oci-authenticator.service",
        "usr/lib/systemd/user/flatpak-portal.service",
        "usr/lib/systemd/user/flatpak-session-helper.service",
        "usr/lib/sysusers.d/flatpak.conf", "usr/lib/tmpfiles.d/flatpak.conf",
    ),
    "ostree": (
        # BrOS boots Limine. GRUB reads this only during grub-mkconfig.
        "etc/grub.d/15_ostree",
        "etc/ostree/", "etc/ostree/remotes.d/",
        # This config and install hook are used only with an OSTree initramfs.
        "etc/ostree-mkinitcpio.conf", "usr/lib/initcpio/install/ostree",
        # The generator activates only with an OSTree kernel command line.
        "usr/lib/systemd/system-generators/ostree-system-generator",
        "usr/lib/systemd/system/ostree-boot-complete.service",
        "usr/lib/systemd/system/ostree-finalize-staged-hold.service",
        "usr/lib/systemd/system/ostree-finalize-staged.service",
        "usr/lib/systemd/system/ostree-prepare-root.service",
        "usr/lib/systemd/system/ostree-remount.service",
        "usr/lib/systemd/system/ostree-state-overlay@.service",
        "usr/lib/tmpfiles.d/ostree-tmpfiles.conf",
    ),
}
PACKAGE_LINKS = {("ostree", "etc/grub.d/15_ostree"): "usr/lib/libostree/grub2-15_ostree"}


@cache
def version_comparator():
    library = C.CDLL("/usr/lib/libalpm.so.16")
    compare = library.alpm_pkg_vercmp
    compare.argtypes = (S, S)
    compare.restype = I
    return compare


def compare_versions(first, second):
    return version_comparator()(first.encode(), second.encode())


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
        self.incoming_names = frozenset()
        self.eligible_extras = frozenset()
        self.blocked_conflicts = set()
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
            self.sync_packages = {}
            for repo, expected in self.frozen_repos:
                database = self.register_syncdb(self.handle, repo.encode(), FROZEN_SIGLEVEL)
                if not database:
                    detail = self.strerror(self.errno(self.handle)).decode()
                    raise ValueError(f"Cannot load frozen solver DB {repo}: {detail}")
                packages = {self.row(pkg)["name"]: pkg for pkg in linked(self.db_get_pkgcache(database))}
                self.sync_packages.update(packages)
                actual = inventory([self.row(pkg) for pkg in packages.values()])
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
            incoming = self.pkg_get_name(conflict.first)
            blocker = self.pkg_get_name(conflict.second)
            request.answer = (
                (incoming == b"bros-qoopa" and blocker == b"noctalia")
                or (incoming in self.incoming_names and blocker in self.eligible_extras
                    and self.pkg_get_db(conflict.second) == self.get_localdb(self.handle))
            )
            if not request.answer:
                self.blocked_conflicts.update(name.decode() for name in (incoming, blocker) if name)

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

    def zlib_replacements(self):
        """Accept the live repository's name changes when it declares the same ABIs."""
        libc = C.CDLL(None)
        libc.free.argtypes = (P,)

        def declarations(package, getter):
            values = set()
            for dependency in linked(getter(package)):
                value = self.dep_compute_string(dependency)
                try:
                    values.add(C.string_at(value).decode())
                finally:
                    libc.free(value)
            return values

        accepted = {}
        local = self.get_localdb(self.handle)
        for name, abi in (("zlib", "libz.so=1-64"), ("lib32-zlib", "libz.so=1-32")):
            replacement = f"{name}-ng-compat"
            package = self.db_get_pkg(local, replacement.encode())
            if (not self.db_get_pkg(local, name.encode()) and package
                    and {name, abi} <= declarations(package, self.pkg_get_provides)
                    and name in declarations(package, self.pkg_get_replaces)):
                accepted[name] = replacement
        return accepted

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

    def check_paths(self, package, *, incoming, archive=None):
        name = self.row(package)["name"]
        shell = name in {"noctalia", "bros-qoopa"}
        if self.pkg_has_scriptlet(package) or self.pkg_get_backup(package):
            raise ValueError(f"{name} carries an unsupported package script or configuration backup.")
        listing = self.pkg_get_files(package).contents
        members = listing.files[:listing.count]
        paths = [member.name.decode() for member in members]
        links = {path for path, member in zip(paths, members) if incoming and stat.S_ISLNK(member.mode)}
        if links and archive is not None:
            with tarfile.open(archive, "r|zst") as package_tar:
                checked_links = set()
                for member in package_tar:
                    path = member.name.removeprefix("./")
                    if path not in links:
                        continue
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(path), member.linkname)).lstrip("/")
                    allowed_target = PACKAGE_LINKS.get((name, path))
                    target_ok = (target == allowed_target if allowed_target is not None else
                                 path.startswith("usr/") and target.startswith(("usr/bin/", "usr/lib/", "usr/share/")))
                    if not member.issym() or not target_ok:
                        raise ValueError(f"Package symbolic link is outside the authorized footprint: {path}")
                    checked_links.add(path)
                if links != checked_links:
                    raise ValueError(f"Package symbolic links differ from the archive list for {name}.")
        else:
            checked_links = set()
        if shell and "usr/bin/noctalia" not in paths:
            raise ValueError("Shell package file list is missing usr/bin/noctalia.")
        for path, member in zip(paths, members):
            parts = path.rstrip("/").split("/")
            directory = stat.S_ISDIR(member.mode) if incoming else path.endswith("/")
            if shell:
                allowed = path in SHELL_FILES or path.startswith(SHELL_TREES)
                if directory:
                    allowed |= any(item.startswith(path) for item in (*SHELL_TREES, *SHELL_FILES))
            else:
                allowed = path == "usr/" or (path.startswith(("usr/bin/", "usr/include/", "usr/lib/", "usr/share/"))
                    and not path.startswith(("usr/lib/modules/", "usr/lib/firmware/", "usr/lib/systemd/",
                                             "usr/lib/initcpio/", "usr/share/secureboot/", "usr/share/libalpm/")))
                allowed |= any(path == item and (not item.endswith("/") or directory)
                               or (directory and item.startswith(path))
                               for item in PACKAGE_SYSTEM_PATHS.get(name, ()))
            if (not allowed or any(part in {"", ".", ".."} for part in parts)
                    or (incoming and not (directory or stat.S_ISREG(member.mode) or path in checked_links))):
                raise ValueError(f"Package path is outside the authorized footprint: {path}")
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
        return self.prepare_batch([(payload, artifact)], [])

    def begin_batch(self, names, removals, eligible_extras):
        self.incoming_paths = []
        self.outgoing_paths = []
        self.incoming_names = {name.encode() for name in names}
        self.eligible_extras = {name.encode() for name in eligible_extras}
        self.blocked_conflicts.clear()
        local = self.get_localdb(self.handle)
        for name in removals:
            # The qualified first replacement is already handled by the exact conflict callback.
            if name != "noctalia":
                package = self.db_get_pkg(local, name.encode())
                if not package:
                    raise ValueError(f"Could not find the installed package {name}.")
                self.checked(self.remove_pkg, package)
        return local

    def prepare_batch(self, payloads, removals, *, eligible_extras=()):
        local = self.begin_batch((artifact["name"] for _, artifact in payloads), removals, eligible_extras)
        for payload, artifact in payloads:
            package = P()
            # This handle has no registered sync DBs. The private archive has
            # already been authenticated by the signed release and checked.
            self.checked(self.pkg_load, bytes(payload), 1, 0, C.byref(package))
            try:
                wanted = {key: artifact[key] for key in ("name", "version", "arch")}
                if self.row(package) != wanted:
                    raise ValueError("Package metadata differs from the signed identity.")
                archive = payload if artifact.get("compatibility_archive") else None
                self.incoming_paths.extend(self.check_paths(package, incoming=True, archive=archive))
                old = self.db_get_pkg(local, wanted["name"].encode())
                if old:
                    self.outgoing_paths.extend(self.check_paths(old, incoming=False))
                self.checked(self.add_pkg, package)
            except BaseException:
                self.pkg_free(package)
                raise
        return self.finish_batch(check_paths=True)

    def prepare_repository_batch(self, names, removals, *, eligible_extras=()):
        """Resolve against verified metadata without opening packages or changing files."""
        self.begin_batch(names, removals, eligible_extras)
        for name in sorted(names):
            self.checked(self.add_pkg, self.sync_packages[name])
        return self.finish_batch(check_paths=False)

    def finish_batch(self, *, check_paths):
        details = Link()
        if self.trans_prepare(self.handle, C.byref(details)) != 0:
            error = self.errno(self.handle)
            if error != UNSATISFIED_DEPS:
                names = self.blocked_conflicts or {name.decode() for name in self.incoming_names}
                affected = ", ".join(sorted(names)) or "the signed package set"
                detail = self.strerror(error).decode()
                raise ValueError(f"BrOS could not prepare {affected}: {detail}. The system was left unchanged.")
            targets = []
            for entry in linked(details):
                missing = C.cast(entry, C.POINTER(MissingDependency)).contents
                targets.append((missing.target.decode(), (missing.causing_package or b"").decode()))
                self.depmissing_free(entry)
            self.list_free(details)
            removals = {self.row(pkg)["name"] for pkg in linked(self.trans_get_remove(self.handle))}
            raise BlockedDependencies(targets, removals)
        additions = [self.row(pkg) for pkg in linked(self.trans_get_add(self.handle))]
        removed = []
        for package in linked(self.trans_get_remove(self.handle)):
            removed.append(self.row(package)["name"])
            if check_paths:
                self.outgoing_paths.extend(self.check_paths(package, incoming=False))
        return additions, removed

    def check_frozen_upgrade(self):
        # Called only against a copy of the projected local DB, with the new
        # sync databases pre-seeded and without setting a server of any kind.
        self.checked(self.sync_sysupgrade, 0)
        if self.replacement_offered or self.trans_get_add(self.handle) or self.trans_get_remove(self.handle):
            raise ValueError("Frozen sync databases offer an unapproved system upgrade or replacement.")

    def apply(self):
        self.checked(self.trans_commit, C.byref(Link()))

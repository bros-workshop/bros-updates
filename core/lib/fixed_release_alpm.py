"""A locked, repository-free libalpm file transaction (libalpm 16)."""
import ctypes as C
from functools import cache
import hashlib
import os
import posixpath
import shutil
import re
import stat
import tarfile

import roles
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


class Backup(C.Structure):
    _fields_ = [("name", S), ("hash", S)]


class Conflict(C.Structure):
    _fields_ = [("first", P), ("second", P), ("reason", P)]


class Question(C.Structure):
    _fields_ = [("type", I), ("answer", I), ("conflict", C.POINTER(Conflict))]


class MissingDependency(C.Structure):
    _fields_ = [("target", S), ("dependency", P), ("causing_package", S)]


class Dependency(C.Structure):
    _fields_ = [("name", S), ("version", S), ("desc", S), ("name_hash", C.c_ulong), ("mod", I)]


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
DEP_ANY, DEP_EQ, DEP_GE, DEP_LE, DEP_GT, DEP_LT = range(1, 7)

# These distro transitions provide an unversioned package name and a
# versioned SONAME. Their own pkgver is on a different version line.
ZLIB_ABIS = {"zlib": b"libz.so=1-64", "lib32-zlib": b"libz.so=1-32"}

SIGNATURES = {
    "initialize": (P, S, S, C.POINTER(I)),
    "release": (I, P),
    "errno": (I, P),
    "strerror": (S, I),
    "option_set_logcb": (I, P, LogCallback, P),
    "option_add_cachedir": (I, P, S),
    "option_add_noupgrade": (I, P, S),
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
    "pkg_get_reason": (I, P),
    "pkg_get_installdate": (C.c_int64, P),
    "pkg_get_depends": (Link, P),
    "pkg_get_optdepends": (Link, P),
    "pkg_get_provides": (Link, P),
    "pkg_get_replaces": (Link, P),
    "find_satisfier": (P, Link, S),
    "pkg_get_files": (C.POINTER(FileList), P),
    "pkg_get_backup": (Link, P),
    "pkg_has_scriptlet": (I, P),
    "add_pkg": (I, P, P),
    "remove_pkg": (I, P, P),
    "trans_init": (I, P, I),
    "trans_get_flags": (I, P),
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


# Identical in the sealed SDDM 0.21.0-6 archive and Front Door. The
# replacement must never install a different PAM policy or root script.
GREETER_DEFAULTS = {
    "etc/pam.d/sddm": "d7394292a65ae463926c2c3d2cb4e67bbfeb20995450c8e4c92fe5a28e7c4254",
    "etc/pam.d/sddm-autologin": "1a84cf752782b03b53f66188013bf7e4af4f5e6feb7266bfe58c3faaa20777b4",
    "etc/pam.d/sddm-greeter": "3406bce46be8450e28ddbccfbcd0e1f8fa585d57da8833ff7294cf3aee84bb46",
    "usr/share/sddm/scripts/Xsetup": "497170ab2048d0ba0949a3086e45b1a9dfd9eb5744a9cb6c06b1747212385cc2",
    "usr/share/sddm/scripts/Xstop": "1b3e15216082763fa6d388248c78d864d8a3bcf4c3fb21b1feb9e9c31a30fac0",
}

PACKAGE_SYSTEM_PATHS = {
    **{name: (*GREETER_DEFAULTS, "usr/lib/systemd/system/sddm.service") for name in roles.names("greeter")},
    **{name: ("usr/lib/systemd/user/hyprland-session.target",) for name in roles.names("compositor")},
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
# Pacman's own hooks and the loader's list of folders, as they are in the locked archives. BrOS never runs a hook or
# an install script during an update: these only refresh caches that the programs rebuild for themselves.
LIB32_SYSTEM_PATHS = {
    "lib32-fontconfig": ("usr/share/libalpm/hooks/fontconfig-32.hook",),
    "lib32-glib2": ("usr/share/libalpm/hooks/gio-querymodules-32.hook",
                    "usr/share/libalpm/hooks/gio-remove-module-cache-32.hook"),
    "lib32-glibc": ("etc/ld.so.conf.d/lib32-glibc.conf", "usr/share/libalpm/hooks/12-lib32-glibc-iconvconfig.hook",
                    "usr/share/libalpm/hooks/12-lib32-glibc-remove-iconvconfig-cache.hook"),
}
LIB32_SCRIPTS = {"lib32-fontconfig", "libxcrypt-compat"}
# These paths occur in the retained factory archives. Neither exception
# authorizes unpacking a package into /etc during an update.
HEADER_TREE = "usr/lib/modules/7.3.5-2-cachyos/"
RETIREMENT_SYSTEM_PATHS = {
    "libvlc": ("usr/share/libalpm/hooks/update-vlc-plugin-cache.hook",),
    "plocate": (
        "etc/updatedb.conf", "usr/lib/systemd/system/plocate-updatedb.service",
        "usr/lib/systemd/system/plocate-updatedb.timer",
        "usr/lib/systemd/system/timers.target.wants/plocate-updatedb.timer",
        "var/lib/plocate/CACHEDIR.TAG",
    ),
    "scx-tools": ("usr/lib/systemd/system/scx_loader.service",),
    "cachyos-rate-mirrors": (
        "usr/lib/systemd/system/cachyos-rate-mirrors.service",
        "usr/lib/systemd/system/cachyos-rate-mirrors.timer",
        "usr/share/libalpm/hooks/cachyos-rate-mirrors.hook",
    ),
    "cachyos-hello": ("etc/skel/.config/autostart/cachyos-hello.desktop",),
    "paru": ("etc/paru.conf",),
}
RETIREMENT_BACKUPS = {"paru": "etc/paru.conf", "plocate": "etc/updatedb.conf"}


# Exact outgoing records of hardware/print/stock.json. The digest includes
# every sorted libalpm path, with directory slashes and one newline per path.
PRINT_STOCK = {
    "cups": ("2:2.4.20-1", "b1e73dcf4e1f93c2ec5e19633d6a02cc9c124949fb8f8ff5617608bf46980fd1"),
    "cups-filters": ("2.0.1-3", "15933ab58a6040608a1295e5e524aaa4cbda7005c5f3024d4a82aa3b8daf96e9"),
    "ipp-usb": ("0.9.34-2", "60d53b3bbf9e8ca1326665e68b6b705edf84f3e0f442822de61ce8fd4cb212e9"),
    "libpaper": ("2.2.8-1", "bf3baff749dbbaa1cc639f7f276b78167dfb11e93d57dad15147496cb8f1ebaf"),
    "libcupsfilters": ("2.2.1.r108.g3bf18925-1", "c37f88c1dfa4f5166a4d382ea19b07b5b690bb7a7d1cb2110c38783a9c754d41"),
    "libppd": ("2.1.1-2", "1f500d46b75afcb6f15c469e97c1aef12d9b1b4dcfb7c50d06b1dcf90a1ca842"),
    "pdfio": ("1.6.6-1", "3b717520a47ec0dca8df0c65befba3aa7aa9f750be01d7c4e576edfa7516a4e2"),
}
PRINT_STATE = ("etc/cups/classes.conf", "etc/cups/printers.conf", "etc/cups/subscriptions.conf")
PRINT_BACKUPS = {
    "cups": PRINT_STATE + ("etc/cups/cups-files.conf", "etc/cups/cupsd.conf", "etc/cups/snmp.conf",
                           "etc/logrotate.d/cups", "etc/pam.d/cups"),
    "ipp-usb": ("etc/ipp-usb/ipp-usb.conf",),
    "libpaper": ("etc/papersize",),
}
PRINT_SYSTEM_PATHS = {
    "cups": PRINT_BACKUPS["cups"] + (
        "etc/cups/cups-files.conf.default", "etc/cups/cupsd.conf.default", "etc/cups/snmp.conf.default",
        "etc/cups/ppd/", "etc/cups/ssl/", "usr/lib/systemd/system/cups-lpd.socket",
        "usr/lib/systemd/system/cups-lpd@.service", "usr/lib/systemd/system/cups.path",
        "usr/lib/systemd/system/cups.service", "usr/lib/systemd/system/cups.socket",
        "usr/lib/systemd/system/system-cups.slice", "var/cache/cups/rss/", "var/log/cups/", "var/spool/cups/tmp/",
    ),
    "ipp-usb": PRINT_BACKUPS["ipp-usb"] + ("usr/lib/systemd/system/ipp-usb.service",),
    "libpaper": PRINT_BACKUPS["libpaper"] + ("etc/libpaper.d/", "etc/paperspecs"),
}
PRINT_RUNTIME = {"var/cache/cups/": 0o770, "var/cache/cups/rss/": 0o775, "var/spool/cups/tmp/": 0o1770}


def print_replacement(row, additions, paths, script):
    name = row["name"]
    if name not in PRINT_STOCK or "bros-" + name not in additions:
        return False
    version, digest = PRINT_STOCK[name]
    if (row["version"] != version or row["arch"] != "x86_64" or bool(script) != (name == "cups")
            or any("\n" in path for path in paths)
            or hashlib.sha256(("\n".join(sorted(paths)) + "\n").encode()).hexdigest() != digest):
        raise ValueError(f"BrOS can’t replace the installed copy of {name} {row['version']}. "
                         f"Its version or files are different. Nothing was changed. Remove {name}, then update again.")
    return True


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


def replacement_matches(declaration, version):
    if declaration.mod == DEP_ANY:
        return True
    if not declaration.version:
        return False
    comparison = version_comparator()(version.encode(), declaration.version)
    return {DEP_EQ: comparison == 0, DEP_GE: comparison >= 0, DEP_LE: comparison <= 0,
            DEP_GT: comparison > 0, DEP_LT: comparison < 0}.get(declaration.mod, False)


def declarations(entries):
    for entry in linked(entries):
        yield C.cast(entry, C.POINTER(Dependency)).contents


class Transaction:
    def __init__(self, root, db, logfile, *, db_only=False, frozen_repos=()):
        self.root = root
        self.db = db
        self.logfile = logfile
        self.db_only = db_only
        self.frozen_repos = frozen_repos
        self.replacement_offered = False
        self.incoming_names = frozenset()
        self.halfpipe_swap = False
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
                or (self.halfpipe_swap and incoming == b"bros-halfpipe" and blocker == b"hyprland"
                    and self.pkg_get_db(conflict.second) == self.get_localdb(self.handle))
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

    def removable_stock(self, candidates, stamps, base):
        """Under the transaction lock, retain the dependency closure of every survivor.

        Count all providers of a capability, even if another could satisfy
        the version constraint. Also honor optional dependencies of extras.
        libalpm still prepares and verifies the exact resulting transaction.
        """
        local = self.get_localdb(self.handle)
        packages = {self.pkg_get_name(p).decode(): p for p in linked(self.db_get_pkgcache(local))}
        removable = set()
        providers = {}
        for name in candidates:
            pkg = packages[name]
            if (self.pkg_get_installdate(pkg), self.pkg_get_reason(pkg)) != stamps[name]:
                continue
            removable.add(name)
            for key in [name.encode(), *(d.name for d in declarations(self.pkg_get_provides(pkg)))]:
                providers.setdefault(key, set()).add(name)
        pending = list(packages.keys() - removable)
        while pending and removable:
            name = pending.pop()
            pkg = packages[name]
            dependencies = [self.pkg_get_depends(pkg)]
            if name not in base:
                dependencies.append(self.pkg_get_optdepends(pkg))
            for entries in dependencies:
                for dependency in declarations(entries):
                    for target in providers.get(dependency.name, set()) & removable:
                        removable.remove(target)
                        pending.append(target)
        return removable

    def compatible_replacements(self, locked):
        """Match missing locked names using the installed libalpm package records."""
        local = self.get_localdb(self.handle)
        missing = {name.encode(): (version, arch.encode()) for name, (version, arch) in locked.items()
                   if not self.db_get_pkg(local, name.encode())}
        accepted = {}
        if not missing:
            return accepted
        for package in linked(self.db_get_pkgcache(local)):
            for replacement in declarations(self.pkg_get_replaces(package)):
                target = missing.get(replacement.name)
                if target is None or self.pkg_get_arch(package) != target[1]:
                    continue
                version = target[0]
                if not replacement_matches(replacement, version):
                    continue
                provider = self.pkg_get_name(package).decode()
                name = replacement.name.decode()
                single = C.pointer(Node(package))
                abi = ZLIB_ABIS.get(name)
                if abi and not self.find_satisfier(single, abi):
                    continue
                minimum = f"{name}>={version}".encode()
                legacy_zlib = abi and provider == f"{name}-ng-compat" and any(
                    provide.name == replacement.name and provide.mod == DEP_ANY
                    for provide in declarations(self.pkg_get_provides(package)))
                if self.find_satisfier(single, minimum) or legacy_zlib:
                    accepted.setdefault(name, provider)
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

    def plan_pacsaves(self, backup):
        path = backup.name.decode()
        source = self.root / path
        if not source.exists() and not source.is_symlink():
            return
        metadata = source.lstat()
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != self.root.stat().st_uid
                or metadata.st_mode & 0o022):
            raise ValueError(f"Unsafe package configuration backup: {source}")
        with source.open("rb") as stream:
            original = hashlib.file_digest(stream, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()
        if original.encode() == backup.hash:
            return

        # libalpm increments existing numeric suffixes, including when there
        # are gaps. Bound that rotation and record both sides of each rename.
        saved = source.with_name(source.name + ".pacsave")
        prefix = saved.name + "."
        plan = {str(saved.relative_to(self.root)): path}
        for sibling in saved.parent.iterdir():
            suffix = sibling.name.removeprefix(prefix)
            if sibling == saved:
                number = 0
            elif sibling.name.startswith(prefix) and re.fullmatch(r"[1-9][0-9]*", suffix):
                if len(suffix) > 3:
                    raise ValueError(f"Package configuration backup rotation exceeds its limit: {sibling}")
                number = int(suffix)
            else:
                continue
            metadata = sibling.lstat()
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != self.root.stat().st_uid
                    or metadata.st_mode & 0o022):
                raise ValueError(f"Unsafe package configuration backup rotation: {sibling}")
            old = str(sibling.relative_to(self.root))
            new = str(saved.with_name(f"{saved.name}.{number + 1}").relative_to(self.root))
            plan.setdefault(old, None)
            plan[new] = old
        self.retirement_pacsaves.update(plan)

    def check_paths(self, package, *, incoming, archive=None, retiring=False, replacements=()):
        name = self.row(package)["name"]
        shell = name in {"noctalia", "bros-qoopa"}
        backups = [C.cast(entry, C.POINTER(Backup)).contents for entry in linked(self.pkg_get_backup(package))]
        backup = RETIREMENT_BACKUPS.get(name) if retiring and not incoming else None
        listing = self.pkg_get_files(package).contents
        members = listing.files[:listing.count]
        paths = [member.name.decode() for member in members]
        script = self.pkg_has_scriptlet(package)
        printing = not incoming and print_replacement(self.row(package), replacements, paths, script)
        expected = PRINT_BACKUPS.get(name, ()) if printing else ((backup,) if backup else ())
        greeter = ((incoming and name == "bros-sign-in")
                   or (not incoming and name == "sddm" and "bros-sign-in" in replacements)
                   or (not incoming and name == "bros-sign-in" and b"bros-sign-in" in self.incoming_names))
        if greeter:
            expected = GREETER_DEFAULTS
        # The mirror package only enables/disables its timer. Scriptlets
        # are disabled here and BrOS already disables the timer on install.
        mirror = retiring and not incoming and name == "cachyos-rate-mirrors"
        # This archive records a null backup for a path it never ships.
        if (retiring and not incoming and name == "scx-scheds" and len(backups) == 1
                and backups[0].name == b"etc/default/scx" and backups[0].hash in (None, b"(null)")
                and "etc/default/scx" not in paths):
            backups = []
        quiet = script and name in LIB32_SCRIPTS
        if (script and not printing and not mirror and not quiet) or sorted(entry.name for entry in backups) != sorted(p.encode() for p in expected):
            raise ValueError(f"{name} carries an unsupported package script or configuration backup.")
        for entry in backups:
            if entry.name.decode() not in paths or not (incoming and greeter and entry.hash is None
                                                        or re.fullmatch(rb"[0-9a-f]{32}", entry.hash or b"")):
                raise ValueError(f"{name} has invalid package configuration backup metadata.")
        links = {path for path, member in zip(paths, members) if incoming and stat.S_ISLNK(member.mode)}
        library_paths = ("usr/lib/", "usr/lib32/") if name.startswith("lib32-") else ("usr/lib/",)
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
                                 path.startswith("usr/") and target.startswith(("usr/bin/", "usr/share/", *library_paths)))
                    if name == "linux-cachyos-headers" and path == "usr/src/linux-cachyos":
                        target_ok = target == HEADER_TREE + "build"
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
                allowed = path == "usr/" or (path.startswith(("usr/bin/", "usr/include/", "usr/share/", *library_paths))
                    and not path.startswith(("usr/lib/modules/", "usr/lib/firmware/", "usr/lib/systemd/",
                                             "usr/lib/initcpio/", "usr/share/secureboot/", "usr/share/libalpm/")))
                system_paths = PACKAGE_SYSTEM_PATHS.get(name, ()) + LIB32_SYSTEM_PATHS.get(name, ())
                if name == "linux-cachyos-headers" and (retiring or incoming):
                    # Only the locked build tree, vDSO debug files and source link.
                    # Never authorize a module, kernel image or depmod index.
                    system_paths += (HEADER_TREE + "build/", HEADER_TREE + "vdso/vdso32.so",
                                     HEADER_TREE + "vdso/vdso64.so", "usr/src/linux-cachyos")
                    allowed |= path.startswith(HEADER_TREE + "build/") and ".ko" not in path.split("/")[-1]

                if printing:
                    system_paths += PRINT_SYSTEM_PATHS.get(name, ())
                if retiring and not incoming:
                    system_paths += RETIREMENT_SYSTEM_PATHS.get(name, ())
                allowed |= any(path == item and (not item.endswith("/") or directory)
                               or (directory and item.startswith(path))
                               for item in system_paths)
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
                if printing and name == "cups" and path in PRINT_RUNTIME:
                    mode = PRINT_RUNTIME.get(str(current.relative_to(self.root)) + "/")
                    if mode is not None and (stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0
                                             and metadata.st_gid == 209 and stat.S_IMODE(metadata.st_mode) == mode):
                        continue
                if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != self.root.stat().st_uid
                        or metadata.st_mode & 0o022):
                    raise ValueError(f"Unsafe package parent directory: {current}")
        if greeter and incoming and not self.db_only:
            # A cross-name removal otherwise moves edited files to .pacsave
            # and activates the stock policy. NoUpgrade keeps the live inode
            # in place throughout. Journal the temporary .pacnew for a cut.
            for path in GREETER_DEFAULTS:
                live = self.root / path
                info = live.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != self.root.stat().st_uid
                        or info.st_mode & 0o022 or os.path.lexists(str(live) + ".pacnew")):
                    raise ValueError(f"Unsafe sign-in configuration or unresolved .pacnew: {live}")
                self.checked(self.option_add_noupgrade, path.encode())
                self.greeter_files[path] = info
                paths.append(path + ".pacnew")
        if not self.db_only and not greeter:
            for entry in backups:
                self.plan_pacsaves(entry)
        if printing and name == "cups":
            # Cache and logs live outside the root snapshot. The group-writable
            # spool temp directory is recreated by tmpfiles. All are directories
            # in the pinned archive, with no package-owned files beneath them.
            return [path for path in paths if not path.startswith(("var/cache/", "var/log/")) and path not in PRINT_RUNTIME]
        return paths

    def prepare(self, payload, artifact):
        return self.prepare_batch([(payload, artifact)], [])

    def begin_batch(self, names, removals, eligible_extras):
        self.incoming_paths = []
        self.outgoing_paths = []
        self.retirement_pacsaves = {}
        self.greeter_files = {}
        self.incoming_names = {name.encode() for name in names}
        # All callers have already checked the signed plan. Only consent to
        # this conflict if both sides occur in that same batch.
        self.halfpipe_swap = b"bros-halfpipe" in self.incoming_names and "hyprland" in removals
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

    def prepare_batch(self, payloads, removals, *, eligible_extras=(), retirements=()):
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
        return self.finish_batch(check_paths=True, retirements=retirements)

    def prepare_repository_batch(self, names, removals, *, eligible_extras=()):
        """Resolve against verified metadata without opening packages or changing files."""
        self.begin_batch(names, removals, eligible_extras)
        for name in sorted(names):
            self.checked(self.add_pkg, self.sync_packages[name])
        return self.finish_batch(check_paths=False)

    def finish_batch(self, *, check_paths, retirements=()):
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
            name = self.row(package)["name"]
            removed.append(name)
            if check_paths:
                self.outgoing_paths.extend(self.check_paths(
                    package, incoming=False, retiring=name in retirements,
                    replacements={row["name"] for row in additions}))
        return additions, removed

    def check_frozen_upgrade(self):
        # Called only against a copy of the projected local DB, with the new
        # sync databases pre-seeded and without setting a server of any kind.
        self.checked(self.sync_sysupgrade, 0)
        if self.replacement_offered or self.trans_get_add(self.handle) or self.trans_get_remove(self.handle):
            raise ValueError("Frozen sync databases offer an unapproved system upgrade or replacement.")

    def apply(self):
        if not self.trans_get_flags(self.handle) & NOSCRIPTLET:
            raise ValueError("The package transaction must disable install scripts.")
        self.checked(self.trans_commit, C.byref(Link()))
        if self.db_only:
            return
        for path, original in self.greeter_files.items():
            if not os.path.samestat(original, (self.root / path).lstat()):
                raise ValueError(f"Sign-in configuration changed during the swap: {path}")
            new = self.root / (path + ".pacnew")
            with new.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != GREETER_DEFAULTS[path]:
                    raise ValueError(f"Unexpected sign-in default: {path}")
            new.unlink()
        # Stock CUPS lists empty placeholders as backups. libalpm moved live
        # queues aside. Leave the protected pacsaves intact for Undo.
        for path in PRINT_STATE:
            saved = path + ".pacsave"
            if self.retirement_pacsaves.get(saved) != path:
                continue
            with os.fdopen(os.open(self.root / saved, os.O_RDONLY | os.O_NOFOLLOW), "rb") as original:
                info = os.fstat(original.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                    raise ValueError(f"Unsafe saved printing configuration: {saved}")
                with os.fdopen(os.open(self.root / path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as live:
                    os.fchown(live.fileno(), info.st_uid, info.st_gid)
                    os.fchmod(live.fileno(), stat.S_IMODE(info.st_mode))
                    shutil.copyfileobj(original, live)

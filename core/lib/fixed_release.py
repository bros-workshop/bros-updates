"""Authentication and frozen repository generation for the first fixed release."""
import base64
import hashlib
import json
from itertools import combinations
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile

import roles
from fixed_release_trust import ANCHOR, OID, TAG, authenticate_tag, copy_input, digest, directory, git, require, write_blob

from fixed_release_adopter import (expected, GROUPS, identity, load_json, match,
                                   package_differences, ProfileMismatch, SHA, shape)
from fixed_release_alpm import GREETER_DEFAULTS, compare_versions

FORMAT = "bros-fixed-release-transition-v1"
PROFILE_FORMAT = "bros-fixed-release-transition-v2"
REVISION = "9dcf7121cc856a8026316c720321422d7c28119a"
LEXAR = "3227e9d06a7b4f8fae2c03dbe8c7d67fe9898e6a"
PUBLIC_PREDECESSORS = {
    LEXAR: "v2026.11.0",
    "52c9953757dc29e7739fbffc578fc6202b4256d5": "v2026.11.1",
    "1655377480b8262a806521e4ccce2eb66b8e44da": "v2026.11.2",
    "3a063ca69d36edc30536e8ee845bd5f2ff87a14e": "v2026.11.3",
    "9be30ba0dc85bae1c336f71ba1c544ed26e3878d": "v2026.11.4",
}
LEXAR_WELCOME_LOCK = "f545f647e65042391a2ac1a1869d5eac3408b637172765521ac925c86a9ade12"
LEXAR_WELCOME_PIN = "7eb878717da6b9b142415cc6a0749b42ad8ea7c36b5291c5b67aa97f2d0dfb22"
ORIGINS = {"core", "extra", "multilib", "cachyos", "bros"}
QOOPA_LIMIT = 128 * 1024**2
HOUSE_DIRECTORY = "core/update/fixed-release-data"
HOUSE_BINARY_LIMIT = 64 * 1024**2
HOUSE_SOURCE_LIMIT = 64 * 1024**2
# Pacstrap marks top-level requests explicit. Its local database is copied
# verbatim from the sealed image (dc0b78dc). Bind each name to the original
# %INSTALLDATE% and %REASON% as well as the version and arch in the signed lock.
# A later install, even of identical bytes, is the person's own package.
FACTORY_BATCHES = (
    (1795631378, 0, "cachyos-hello"),
    (1795631379, 0, "cachyos-kernel-manager"),
    (1795631380, 0, "cachyos-packageinstaller"),
    (1795631393, 0, "octopi paru"),
    (1795631392, 0, "nodejs"),
    (1795631392, 1, "ada c-ares simdjson"),
    (1795631393, 1, """
        ghc-libs haskell-ansi-terminal haskell-ansi-terminal-types haskell-character-ps
        haskell-colour haskell-data-fix haskell-dlist haskell-erf haskell-hashable
        haskell-indexed-traversable haskell-integer-conversion haskell-integer-logarithms
        haskell-network-uri haskell-onetuple haskell-optparse-applicative haskell-os-string
        haskell-prettyprinter haskell-prettyprinter-ansi-terminal haskell-primitive
        haskell-quickcheck haskell-random haskell-scientific haskell-splitmix haskell-tagged
        haskell-tasty haskell-terminal-size haskell-th-compat haskell-transformers-compat
        haskell-unordered-containers haskell-vector-stream"""),
    (1795631394, 0, "shellcheck"),
    (1795631394, 1, """
        haskell-aeson haskell-assoc haskell-base-orphans haskell-bifunctors haskell-comonad
        haskell-contravariant haskell-diff haskell-distributive haskell-fgl
        haskell-indexed-traversable-instances haskell-regex-base haskell-regex-tdfa
        haskell-semialign haskell-semigroupoids haskell-statevar haskell-strict
        haskell-text-iso8601 haskell-text-short haskell-th-abstraction haskell-these
        haskell-time-compat haskell-uuid-types haskell-vector haskell-witherable"""),
    (1795631378, 1, "bpf"),
    (1795631379, 1, "scx-manager scx-scheds scx-tools"),
    (1795631380, 0, "cachyos-rate-mirrors"),
    (1795631380, 1, "librustls rate-mirrors"),
    (1795631393, 0, "plocate"),
    (1795631379, 1, "protobuf"),
    (1795631394, 1, """
        aalib aribb24 aribb25 cjson imlib2 libcaca libcddb libdvbpsi libebml libkate libmad
        libmatroska libnfs librist libshout libtiger libvlc live-media lua51
        mbedtls3 sdl12-compat sdl_image twolame vlc-plugin-a52dec vlc-plugin-aalib
        vlc-plugin-alsa vlc-plugin-aom vlc-plugin-archive vlc-plugin-aribb24 vlc-plugin-aribb25
        vlc-plugin-ass vlc-plugin-avahi vlc-plugin-bluray vlc-plugin-caca vlc-plugin-cddb
        vlc-plugin-chromecast vlc-plugin-dav1d vlc-plugin-dbus vlc-plugin-dbus-screensaver
        vlc-plugin-dca vlc-plugin-dvb vlc-plugin-dvd vlc-plugin-faad2 vlc-plugin-ffmpeg
        vlc-plugin-firewire vlc-plugin-flac vlc-plugin-fluidsynth vlc-plugin-freetype
        vlc-plugin-gme vlc-plugin-gnutls vlc-plugin-gstreamer vlc-plugin-inflate vlc-plugin-jack
        vlc-plugin-journal vlc-plugin-jpeg vlc-plugin-kate vlc-plugin-libsecret vlc-plugin-lirc
        vlc-plugin-live555 vlc-plugin-lua vlc-plugin-mad vlc-plugin-matroska vlc-plugin-mdns
        vlc-plugin-modplug vlc-plugin-mpeg2 vlc-plugin-mpg123 vlc-plugin-mtp vlc-plugin-musepack
        vlc-plugin-nfs vlc-plugin-notify vlc-plugin-ogg vlc-plugin-opus vlc-plugin-png
        vlc-plugin-pulse vlc-plugin-samplerate vlc-plugin-sdl vlc-plugin-sftp vlc-plugin-shout
        vlc-plugin-smb vlc-plugin-soxr vlc-plugin-speex vlc-plugin-srt vlc-plugin-svg
        vlc-plugin-tag vlc-plugin-theora vlc-plugin-twolame vlc-plugin-udev vlc-plugin-vorbis
        vlc-plugin-vpx vlc-plugin-x264 vlc-plugin-x265 vlc-plugin-xml vlc-plugins-base
        vlc-plugins-video-output"""),
    (1795631395, 0, "vlc-plugins-all"),
    (1795631395, 1, """
        ftgl glew glm libgoom2 libupnp projectm vlc-plugin-upnp vlc-plugin-zvbi
        vlc-plugins-extra vlc-plugins-visualization"""),
    (1795631381, 0, "cachyos-wallpapers"),
    (1795631387, 1, "clang-libs llvm llvm-lit pahole"),
    (1795631388, 1, "clang compiler-rt lld"),
    (1795631389, 0, "linux-cachyos-headers"),
    (1795631393, 0, "noto-fonts-cjk"),
    (1795631394, 0, "ttf-meslo-nerd"),
)
FACTORY_STAMPS = {name: (date, reason) for date, reason, names in FACTORY_BATCHES for name in names.split()}
NATIVE_RETIREMENTS = frozenset(FACTORY_STAMPS)
HEADERS = "linux-cachyos-headers"
HEADER_TOOLS = {HEADERS, "clang", "clang-libs", "compiler-rt", "lld", "llvm", "llvm-lit", "pahole"}
NVIDIA_FILES = {
    "sign-file": ("usr/lib/bros-install/sign-file", 0o755),
    "sign-modules": ("usr/lib/bros-install/sign-nvidia-modules", 0o755),
    "80-bros-nvidia-sign.hook": ("etc/pacman.d/hooks/80-bros-nvidia-sign.hook", 0o644),
}


def authenticate(private, stage_fd, pending, anchor=ANCHOR, *, first=False):
    authenticate_tag(private, stage_fd, pending, anchor)
    manifest_path = "core/update/fixed-release.json"
    metadata = git(private, "ls-tree", pending["commit"], "--", manifest_path)
    require(metadata.startswith(b"100644 blob "), "Signed manifest must be a regular Git file.")
    manifest = git(private, "show", f"{pending['commit']}:{manifest_path}")
    require(len(manifest) <= 65536, "Fixed-release manifest exceeds 64 KiB.")
    data = load_json(manifest)
    if "minimum_base" in data:
        version = git(private, "show", f"{pending['commit']}:VERSION").split()
        require(bool(version and b"v" + version[0] == pending["tag"].encode()),
                "The signed tag and VERSION differ.")
    if first and "factory" in pending:
        old = pending["predecessor"]
        require(old in PUBLIC_PREDECESSORS and pending["factory"] in {REVISION, LEXAR},
                "Invalid factory provenance in root authorization.")
        policy = git(private, "show", f"{pending['commit']}:core/update/fixed-release-predecessors.json")
        require(len(policy) <= 65536, "Signed predecessor policy exceeds 64 KiB.")
        policy = load_json(policy)
        require(policy["format"] == "bros-fixed-release-predecessors-v1"
                and policy["predecessors"].get(old) == PUBLIC_PREDECESSORS[old],
                "Factory provenance does not match a signed public predecessor.")
    return data, hashlib.sha256(manifest).hexdigest()



# The core root hook has an explicit footprint outside its own script.
# Pin those sources and the programs that dispatch privileged operations.
CORE_ROOT_PREFIXES = (b"core/brand/", b"core/pin/", b"core/lib/fixed_release",
                      b"core/libexec/bro-fixed-release")
# Both the release cutter and the authenticated updater check the same
# inputs before a system generation can run any root hook.
BOOT_SIGNER_FILES = {
    "core/lib/roles.py": ("roles.py", 0o644),
    "installer/secureboot/target/boot-commit": ("boot-commit", 0o755),
    "installer/secureboot/target/refresh": ("refresh-secure-boot", 0o755),
}


def check_boot_signer_files(modes, check=require):
    for path, (_, mode) in BOOT_SIGNER_FILES.items():
        check(modes.get(path) == f"100{mode:o}",
              f"The BrOS release is missing a regular {path} with mode {mode:o}. "
              "Rebuild the update with the Secure Boot files included.")


ROOT_DISPATCH = {
    *(path.encode() for path in BOOT_SIGNER_FILES),
    *(f"installer/secureboot/target/{name}".encode() for name in NVIDIA_FILES),
    b"bin/bro", b"core/hooks/install-root", b"core/lib/hooks.sh",
    b"core/lib/root-hooks.sh", b"core/lib/release-path.sh", b"core/lib/update.py",
    b"core/lib/update_packages.py", b"core/lib/update_snapshots.py", b"core/lib/fixed_desktop_outputs.py",
    b"core/lib/boot_identity.py",
    b"core/libexec/bro-install", b"core/libexec/bro-release", b"core/libexec/bro-uninstall",
    b"core/libexec/bro-update", b"core/update/protocol",
}
TRANSITION_INPUTS = {b"core/update/fixed-release.json", b"core/update/fixed-release-predecessors.json"}


def desktop_projection(private, commit):
    entries = [(entry, entry.split(b"\t", 1)[1])
               for entry in git(private, "ls-tree", "-rz", commit).split(b"\0") if entry]
    # Match root_components(): a top-level component can ship install-root.
    # Pin the whole non-core component, covering its helpers and templates
    # without trying to infer shell source dependencies.
    root_components = {path.split(b"/", 1)[0] for _, path in entries
                       if path.count(b"/") == 2 and path.endswith(b"/hooks/install-root")}
    root_components.discard(b"core")
    protected = hashlib.sha256()
    transition = hashlib.sha256()
    for entry, path in entries:
        if path in TRANSITION_INPUTS or path.startswith(b"core/update/fixed-release-data/"):
            transition.update(entry + b"\0")
        elif (path.split(b"/", 1)[0] in root_components or path in ROOT_DISPATCH
              or path.startswith(CORE_ROOT_PREFIXES)):
            protected.update(entry + b"\0")
    return {"protected": protected.hexdigest(), "transition": transition.hexdigest()}


def check_desktop_candidate(private, stage_fd, candidate, journal, anchor=ANCHOR):
    require(journal["phase"] == "active", "The installed package freeze is not active.")
    baseline = journal["authorization"]
    require(baseline["channel"] == "stable" and match(TAG, baseline["tag"]),
            "The protected freeze has no signed Stable baseline.")
    authenticate_tag(private, stage_fd, candidate, anchor)
    tag, commit = candidate["tag"], candidate["commit"]
    numbers = lambda ref: tuple(int(part) for part in ref[1:].split("."))
    require(numbers(tag) > numbers(baseline["tag"]) or
            (tag, commit) == (baseline["tag"], baseline["commit"]),
            "This release predates or differs from the protected package freeze.")
    entry = git(private, "ls-tree", commit, "--", "VERSION")
    require(entry.startswith(b"100644 blob ") and
            int(git(private, "cat-file", "-s", f"{commit}:VERSION")) <= 4096,
            "The signed release needs a regular VERSION file.")
    version = git(private, "show", f"{commit}:VERSION").split()
    require(version and tag.encode() == b"v" + version[0], "The signed tag and VERSION differ.")
    require(not git(private, "ls-tree", commit, "--", "core/update/system-packages.json"),
            "This release requires a system package update that the installed verifier cannot apply.")
    expected = journal.get("desktop_projection")
    require(expected, "The installed freeze has no protected desktop update baseline.")
    actual = desktop_projection(private, commit)
    require(actual["protected"] == expected["protected"] and
            actual["transition"] in {expected["transition"], hashlib.sha256().hexdigest()},
            "This release changes files that require a new system generation.")


# The oldest release a new one updates from: route.json tells the desktop, minimum_base tells root. Only the updaters
# of 12.0 and 12.1 get this far without having read route.json. The publisher checks that all three agree.
OLDEST_BASE = "v2026.12.4"


def validate_successor(previous, pending, manifest):
    """Admit newer signed generations from a supported, root-recorded base."""
    active = previous["authorization"]
    minimum = manifest.get("minimum_base")

    def version(ref):
        require(isinstance(ref, str) and TAG.fullmatch(ref), "Invalid Stable release tag.")
        return tuple(map(int, ref[1:].split(".")))

    require(previous["phase"] == "active"
            and active["channel"] == pending["channel"] == "stable"
            and type(minimum) is int and minimum >= 1
            and pending["commit"] != active["commit"]
            and type(pending["sequence"]) is int and pending["sequence"] > active["sequence"]
            and manifest.get("sequence") == pending["sequence"]
            and pending["selected"] == active["selected"]
            and pending.get("factory") == active.get("factory")
            and version(pending["tag"]) > version(active["tag"]),
            "This update does not match your installed BrOS release.")
    require(minimum <= active["sequence"],
            f"BrOS {pending['tag']} needs BrOS {OLDEST_BASE} or newer. "
            f"Run bro update --to {OLDEST_BASE}, then run bro update again.")
    require(retirement_names(manifest).issuperset(previous.get("retirements", ())),
            "This release would reintroduce retired factory packages.")
    require(set(included_groups(manifest)).issuperset(previous.get("included_groups", ())),
            "This release would take Steam's parts away again.")


def ahead_inventory(actual, target):
    """Keep same-architecture packages already ahead of the signed release."""
    return {name: actual[name] for name in sorted((actual.keys() & target.keys()) - COMPOSITOR)
            if actual[name][1] == target[name][1] and actual[name][0] != target[name][0]
            and compare_versions(actual[name][0], target[name][0]) > 0}


def profile_differences(wanted, actual, *, allow_ahead=False, replacements=(), retired=()):
    differences = [item for item in package_differences(wanted, actual)
                   if item[0] not in retired]
    if allow_ahead:
        ahead = ahead_inventory(actual, wanted)
        providers = set(replacements.values()) - wanted.keys() if replacements else set()
        differences = [item for item in differences
                       if item[0] not in ahead and item[0] not in replacements and item[0] not in providers]
    return differences


STOCK_COMPOSITOR, HALFPIPE = roles.names("compositor")
COMPOSITOR = frozenset((STOCK_COMPOSITOR, HALFPIPE))
HALFPIPE_MODULES = frozenset(f"hypr-{name}.so" for name in
                             ("bruddy", "drip", "kickflip", "notices", "outline", "pacer", "showoff-mixer"))
HALFPIPE_LIBRARIES = ("aquamarine", "hyprcursor", "hyprgraphics", "hyprlang", "hyprutils", "hyprwire", "hyprland-guiutils")
SYSTEM_FOUNDATION = re.compile(
    r"(?:linux(?:$|-)|(?:" + "|".join(re.escape(name) for name in roles.names("bootloader")) + r")(?:$|-)|grub(?:$|-)|shim(?:$|-)|sbctl$|mkinitcpio(?:$|-)|"
    r"(?:lib32-)?nvidia(?:$|-)|pacman$|(?:lib32-)?glibc$|eglexternalplatform$)"
)
DRIVER_DOWNGRADES = re.compile(r"(?:lib32-)?(?:mesa(?:$|-)|vulkan(?:$|-)|xf86-video-)")
# The one foundation swap a signed release may carry: stock Limine for the BrOS
# build that falls back to limine.conf.good. The signed root hooks re-sign and
# publish its loader through boot-commit, and the boot check accepts it only
# when it is that package's program.
HOUSE_FOUNDATION = {roles.ROLES["bootloader"].stock: roles.ROLES["bootloader"].houses[0]}


def compatible_replacements(transaction, locked):
    return transaction.compatible_replacements({
        name: value for name, value in locked.items()
        if name not in COMPOSITOR | frozenset(roles.names("shell"))
        and not SYSTEM_FOUNDATION.match(name) and not DRIVER_DOWNGRADES.match(name)
    })


TWIN_LIBRARY = "lib32-glibc"


def generation_delta(before, after, *, repairs=(), header_change=False, halfpipe=False):
    """Derive the only permitted transaction from complete package inventories."""
    changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
    downgrades = {name for name in changed & before.keys() & after.keys()
                  if compare_versions(after[name][0], before[name][0]) < 0}
    protected = sorted(name for name in downgrades
                       if SYSTEM_FOUNDATION.match(name) or DRIVER_DOWNGRADES.match(name))
    require(not protected, "BrOS would have to downgrade protected system packages: " + ", ".join(protected) + ".")
    # A target that installs the house loader in place of an installed loader may
    # remove the stock package and add or upgrade the house one. Downgrades stay refused.
    swaps = {name for stock, house in HOUSE_FOUNDATION.items()
             if house in after and stock not in after and (stock in before or house in before)
             for name in (stock, house)}
    # A repair may correct a version, never add or remove a compositor.
    # Only the signed house declaration can authorize the first swap.
    if halfpipe:
        require(len(COMPOSITOR & before.keys()) == 1 and COMPOSITOR & after.keys() == {HALFPIPE},
                "The Halfpipe transaction needs exactly one installed compositor.")
        swaps.update(COMPOSITOR)
    if header_change and (HEADERS in before) != (HEADERS in after):
        swaps.add(HEADERS)
    # Steam's 32-bit programs need the C library's 32-bit twin on a PC that had none. Changing one that is
    # there stays refused, and so does a twin of another build.
    if TWIN_LIBRARY in after and TWIN_LIBRARY not in before:
        require(after.get("glibc", ("",))[0] == after[TWIN_LIBRARY][0] == before.get("glibc", ("",))[0],
                "The 32-bit C library does not match the one on this PC.")
        swaps.add(TWIN_LIBRARY)
    require(not any((SYSTEM_FOUNDATION.match(name) and name not in swaps)
                    or (name in COMPOSITOR and name not in swaps
                        and not (name in repairs and name in before and name in after)) for name in changed),
            "This update changes the boot or system foundation and cannot be installed here.")
    require(not downgrades - set(repairs),
            "BrOS would have to install older versions of " + ", ".join(sorted(downgrades - set(repairs))) + ".")
    return ({name: after[name] for name in sorted(changed & after.keys())},
            sorted(before.keys() - after.keys()))


def artifact(row, limit):
    require(match(SHA, row.get("sha256")) and type(row.get("size")) is int
            and 0 < row["size"] <= limit, "Invalid signed artifact size or digest.")


def profiles():
    for count in range(len(GROUPS) + 1):
        yield from combinations(sorted(GROUPS), count)


def profile_name(selected):
    return "+".join(selected) or "base"


def lexar_welcome_profiles():
    return {profile_name(groups) for groups in profiles() if "welcome" in groups}


def verify_lexar_evidence(evidence, lock_sha256):
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
    require(hashlib.sha256(canonical).hexdigest() == LEXAR_WELCOME_PIN,
            "Lexar Welcome evidence differs from the qualified package supplement.")
    require(evidence["predecessor"] == LEXAR and evidence["lock_sha256"] == lock_sha256 == LEXAR_WELCOME_LOCK,
            "Lexar Welcome evidence does not qualify this predecessor and lock.")


def retirement_names(manifest):
    if "retirements" not in manifest:
        return set()
    names = manifest["retirements"]
    require(manifest.get("root_hooks") is True and type(names) is list
            and 0 < len(names) <= len(NATIVE_RETIREMENTS)
            and all(isinstance(name, str) and name in NATIVE_RETIREMENTS for name in names)
            and len(names) == len(set(names)), "Invalid signed native package retirements.")
    return set(names)


# A group every PC gets once a release includes it, whatever its factory profile says, less the packages BrOS
# has its own answer for. Steam starts with installer/apps/steam, and Valve's closed files are never in a release.
INCLUDED_GROUPS = {"steam": frozenset({"steam"})}


def included_groups(manifest):
    names = manifest.get("included_groups", [])
    require(type(names) is list and all(isinstance(name, str) and name in INCLUDED_GROUPS for name in names)
            and len(names) == len(set(names)) and (not names or manifest.get("root_hooks") is True),
            "Invalid signed package groups.")
    return names


def included_names(lock, manifest):
    """The packages a release brings to every PC because of its included groups."""
    return {name for group in included_groups(manifest) for name in lock["groups"][group]
            if name not in INCLUDED_GROUPS[group]}


DRIVER, DRIVER_32 = "nvidia-utils", "lib32-nvidia-utils"


def upstream_version(row):
    return row["version"].rpartition("-")[0]


def package_blob(row):
    """Give Git a stable delta base. Pacman keeps the versioned filename."""
    return row["name"] + ".pkg.tar.zst" if row["origin"] == "bros" else row["filename"]


def house_rows(manifest):
    """Validate the signed stock-to-house declarations before selecting a closure."""
    houses = manifest.get("house_packages", {})
    require(isinstance(houses, dict) and len(houses) <= 32
            and (not houses or manifest.get("root_hooks") is True),
            "Invalid signed house package collection.")
    assigned = set()
    for stock, entry in houses.items():
        require(re.fullmatch(r"[a-z0-9][a-z0-9@+_.-]*", stock) and not stock.startswith("bros-")
                and stock != "noctalia"
                and (stock in HOUSE_FOUNDATION or not SYSTEM_FOUNDATION.match(stock))
                and not DRIVER_DOWNGRADES.match(stock),
                f"House packages cannot replace {stock} in this transaction.")
        shape(entry, {"package", "source", "fork_commit", "builder_sha256", "source_date_epoch"},
              "house package declaration")
        package, source = entry["package"], entry["source"]
        shape(package, {"name", "version", "arch", "origin", "filename", "sha256", "size"}, "house package pin")
        name, _ = identity(package)
        require(name.startswith("bros-") and name != "bros-qoopa" and name not in assigned
                and (stock == "sddm") == (name == "bros-sign-in")
                and HOUSE_FOUNDATION.get(stock, name) == name
                and (stock == STOCK_COMPOSITOR) == (name == HALFPIPE),
                f"Invalid house package identity for {stock}.")
        validate_repository_rows({name: package}, houses={name})
        artifact(package, HOUSE_BINARY_LIMIT)
        shape(source, {"name", "sha256", "size"}, "corresponding source pin")
        require(isinstance(source["name"], str)
                and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+-]*[.]tar[.]gz", source["name"]),
                "Use a regular, versioned corresponding-source archive.")
        artifact(source, HOUSE_SOURCE_LIMIT)
        require(match(OID, entry["fork_commit"]) and match(SHA, entry["builder_sha256"])
                and type(entry["source_date_epoch"]) is int and entry["source_date_epoch"] > 0,
                "Invalid signed house build provenance.")
        assigned.add(name)
    return houses


def select_manifest(manifest, selected, factory=None):
    use_lexar = factory == LEXAR and "welcome" in selected
    if not isinstance(manifest, dict) or manifest.get("format") != PROFILE_FORMAT:
        require(not use_lexar, "Lexar Welcome requires a signed profile matrix.")
        return manifest
    optional = {"lexar_welcome", "minimum_base", "additions", "additional_packages", "restore_catalog",
                "root_hooks", "retirements", "house_packages", "included_groups"} & manifest.keys()
    shape(manifest, {"format", "sequence", "revision", "lock", "qoopa", "profiles"} | optional,
          "fixed-release profile manifest")
    require(isinstance(selected, list) and all(isinstance(group, str) for group in selected)
            and tuple(selected) in set(profiles()), "Invalid root-authorized factory profile.")
    variants = manifest["profiles"]
    shape(variants, {profile_name(groups) for groups in profiles()}, "factory profile matrix")
    name = profile_name(selected)
    result = {key: manifest[key] for key in ("sequence", "revision", "lock", "qoopa")} | {
        "format": FORMAT, "selected": selected, "databases": variants[name],
    }
    if "root_hooks" in optional:
        require(manifest["root_hooks"] is True, "Invalid signed system hook setting.")
        result["root_hooks"] = True
    if "retirements" in optional:
        result["retirements"] = sorted(retirement_names(manifest))
    if "house_packages" in optional:
        result["house_packages"] = house_rows(manifest)
    if "included_groups" in optional:
        result["included_groups"] = included_groups(manifest)
    if "minimum_base" in optional:
        result["minimum_base"] = manifest["minimum_base"]
    if "additions" in optional:
        additions = manifest["additions"]
        require(type(additions) is list and len(additions) <= 32
                and all(isinstance(name, str) and re.fullmatch(r"[a-z0-9@+_.-]+", name) for name in additions)
                and len(additions) == len(set(additions)), "Invalid signed package additions.")
        result["additions"] = additions
    if "lexar_welcome" in optional:
        supplement = manifest["lexar_welcome"]
        shape(supplement, {"evidence", "extra_databases"}, "Lexar Welcome supplement")
        evidence = supplement["evidence"]
        verify_lexar_evidence(evidence, manifest["lock"]["sha256"])
        if "additions" in result:
            result["supplemental_packages"] = evidence["packages"]
        shape(supplement["extra_databases"], lexar_welcome_profiles(), "Lexar Welcome database matrix")
        if use_lexar:
            pin = supplement["extra_databases"][name]
            require(pin["cache"] == [evidence["cache"]], "Lexar Welcome cache differs from reviewed evidence.")
            result["databases"] = variants[name] | {"extra": pin}
            result["lexar_welcome"] = evidence
    if "additional_packages" in optional:
        extra = manifest["additional_packages"]
        known = result.get("supplemental_packages", {})
        require(isinstance(extra, dict) and extra.keys() <= set(result.get("additions", ()))
                and not extra.keys() & known.keys(),
                "Invalid signed supplemental packages.")
        for name, row in extra.items():
            require(identity(row)[0] == name and row.get("origin") != "bros",
                    "Invalid signed supplemental package identity.")
        result["supplemental_packages"] = known | extra
    if "restore_catalog" in optional:
        result["restore_catalog"] = manifest["restore_catalog"]
    require(not use_lexar or "lexar_welcome" in optional, "Signed release is missing the Lexar Welcome supplement.")
    return result


def profile_db_path(manifest, origin):
    name = profile_name(manifest["selected"])
    if origin == "extra" and "lexar_welcome" in manifest:
        name = f"lexar-{name}"
    return f"{name}/{origin}.db"


def profile_lock(lock, manifest):
    if "lexar_welcome" not in manifest:
        return lock
    evidence = manifest["lexar_welcome"]
    verify_lexar_evidence(evidence, manifest["lock"]["sha256"])
    group = evidence["group"]
    require(group in manifest["selected"], "Lexar evidence requires the Welcome selection.")
    packages = lock["packages"]
    groups = lock["groups"]
    extra = evidence["packages"]
    require(not extra.keys() & {row["name"] for row in packages.values()}
            and not {row["sha256"] for row in extra.values()} & packages.keys()
            and not extra.keys() & lock["preserve"].keys(),
            "Lexar Welcome packages conflict with the factory lock.")
    return lock | {
        "packages": packages | {row["sha256"]: row for row in extra.values()},
        "groups": groups | {group: groups[group] | {name: row["sha256"] for name, row in extra.items()}},
    }


def match_profile(manifest, lock, factory, actual, *, transaction=None):
    reports = []
    for groups in profiles():
        selected = list(groups)
        variant = select_manifest(manifest, selected, factory)
        selected_lock = profile_lock(lock, variant)
        wanted = expected(selected_lock, selected)
        replacements = {}
        if transaction is not None and manifest.get("root_hooks") is True:
            locked = {name: value for name, value in wanted.items() if name not in selected_lock["preserve"]}
            replacements = compatible_replacements(transaction, locked)
        differences = profile_differences(wanted, actual, allow_ahead=manifest.get("root_hooks") is True,
                                          replacements=replacements, retired=retirement_names(variant))
        reports.append((differences, variant))
    matches = [variant for differences, variant in reports if not differences]
    if not matches and manifest.get("root_hooks"):
        # A profile is confirmed by all of its locked packages. Of those
        # confirmed profiles, retain the most specific one without treating
        # individual packages from an unselected group as required.
        full = [(len(differences), variant) for differences, variant in reports
                if all(tested is None for _, tested, _ in differences)]
        if full:
            closest = min(count for count, _ in full)
            matches = [variant for count, variant in full if count == closest]
    if not matches:
        closest = min(reports, key=lambda report: len(report[0]))[0]
        raise ProfileMismatch(closest)
    require(len(matches) == 1, "Installed packages match more than one signed profile.")
    return matches[0]


def read_manifest(manifest, pending, stage_fd, private):
    use_lexar = pending.get("factory") == LEXAR and "welcome" in pending["selected"]
    supplement = {"lexar_welcome"} if use_lexar else set()
    shape(manifest, {"format", "sequence", "revision", "selected", "lock", "qoopa", "databases"}
          | supplement | ({"minimum_base", "additions", "root_hooks", "supplemental_packages",
                           "restore_catalog", "retirements", "house_packages", "included_groups"} & manifest.keys()),
          "fixed-release manifest")
    require(manifest["format"] == FORMAT and type(manifest["sequence"]) is int
            and manifest["sequence"] == pending["sequence"]
            and manifest["revision"] == REVISION and manifest["selected"] == pending["selected"],
            "Signed release does not match the root transition selection.")
    lock_pin = manifest["lock"]
    shape(lock_pin, {"sha256", "size"}, "lock pin")
    artifact(lock_pin, 8 * 1024**2)
    lock_path = private / "lock.json"
    copy_input(stage_fd, "lock.json", lock_path, limit=lock_pin["size"], **lock_pin)
    lock = load_json(lock_path.read_bytes())
    require(lock.get("revision") == REVISION, "Lock is for a different predecessor.")
    lock = profile_lock(lock, manifest)
    require(expected(lock, pending["selected"])["noctalia"] == ("5.6.0-1", "x86_64"),
            "Only the oz5 Noctalia 5.6.0-1 predecessor is authorized.")

    qoopa = manifest["qoopa"]
    shape(qoopa, {"name", "version", "arch", "sha256", "size"}, "Qoopa pin")
    require(identity(qoopa)[0] == "bros-qoopa" and qoopa["arch"] == "x86_64",
            "The Qoopa artifact must target x86_64.")
    artifact(qoopa, QOOPA_LIMIT)
    payload = private / "bros-qoopa.pkg.tar.zst"
    copy_input(stage_fd, payload.name, payload, limit=qoopa["size"],
               sha256=qoopa["sha256"], size=qoopa["size"])
    return lock, payload


def closure(lock, manifest):
    retired = retirement_names(manifest)
    require(retired <= lock["groups"]["base"].keys()
            and not retired.intersection(manifest.get("additions", ()))
            and not retired.intersection(manifest.get("supplemental_packages", {})),
            "Native retirements must refer only to factory packages outside signed additions.")
    rows = {}
    included = included_groups(manifest)
    replaced = {"noctalia"}.union(*(INCLUDED_GROUPS[group] for group in included))
    for group in dict.fromkeys(["base", *manifest["selected"], *included]):
        for name, key in lock["groups"][group].items():
            row = lock["packages"][key]
            require(name not in rows or rows[name] == row, f"Conflicting bytes for {name}.")
            if name not in replaced:
                rows[name] = row
    for name in manifest.get("additions", ()):
        require(name not in {"noctalia", "bros-qoopa"}, "Invalid additional shell package.")
        matches = [row for row in lock["packages"].values() if row["name"] == name]
        if not matches and name in manifest.get("supplemental_packages", {}):
            matches = [manifest["supplemental_packages"][name]]
        require(len(matches) == 1 and (name not in rows or matches[0] == rows[name]),
                f"Additional package is not unique in the signed lock: {name}")
        rows[name] = matches[0]
    for name in retired:
        require(name in rows, f"Retired package is missing from the factory closure: {name}")
        old = rows.pop(name)
        require(lock["groups"]["base"][name] == old.get("sha256"),
                f"Retired package has an invalid factory lock entry: {name}")
        validate_repository_rows({name: old})
    installed_houses = set()
    for stock, entry in house_rows(manifest).items():
        require(stock not in retired, f"House replacement also retires {stock}.")
        if stock in rows:
            old = rows.pop(stock)
            package = entry["package"]
            require(package["arch"] in {old["arch"], "any"} and package["name"] not in rows,
                    f"House replacement does not match the profile for {stock}.")
            rows[package["name"]] = package
            installed_houses.add(package["name"])
    qoopa = manifest["qoopa"]
    rows["bros-qoopa"] = {
        **qoopa, "origin": "bros",
        "filename": f"bros-qoopa-{qoopa['version']}-x86_64.pkg.tar.zst",
    }
    validate_repository_rows(rows, houses=installed_houses)
    # Every 32-bit game draws through the driver's 32-bit twin. The two only work together at one version.
    if included and (DRIVER in rows or DRIVER_32 in rows):
        require(DRIVER in rows and DRIVER_32 in rows
                and upstream_version(rows[DRIVER]) == upstream_version(rows[DRIVER_32]),
                f"{DRIVER} and {DRIVER_32} must be in one release at the same driver version.")
    restore_catalog(manifest, rows)
    return rows


def validate_repository_rows(rows, *, houses=()):
    for name, row in rows.items():
        require(identity(row)[0] == name, "Package name differs from its signed identity.")
        require(row["origin"] in ORIGINS and
                (row["origin"] == "bros") == (name == "bros-qoopa" or name in houses) and
                row["filename"] == f"{row['name']}-{row['version']}-{row['arch']}.pkg.tar.zst",
                "Invalid frozen package filename or origin.")
        artifact(row, 8 * 1024**3)


def restore_catalog(manifest, required):
    rows = manifest.get("restore_catalog", {})
    require(isinstance(rows, dict) and len(rows) <= 64 and not rows.keys() & required.keys()
            and not rows.keys() & ({"noctalia", "bros-qoopa"} | retirement_names(manifest) | house_rows(manifest).keys()),
            "Invalid signed package recovery catalog.")
    validate_repository_rows(rows)
    return rows


def db_fields(data):
    result = {}
    for block in data.decode().strip().split("\n\n"):
        label, *values = block.splitlines()
        require(re.fullmatch(r"%[A-Z0-9]+%", label) and label not in result and values,
                "Invalid sync DB field.")
        result[label] = values
    return result


def verify_database(path, origin, rows):
    remaining = {name for name, row in rows.items() if row["origin"] == origin}
    directories = set()
    records = set()
    with tarfile.open(path) as archive:
        for entry in archive:
            name = entry.name.removeprefix("./").rstrip("/")
            if entry.isdir():
                require(re.fullmatch(r"[A-Za-z0-9@_+.:-]+", name) and name not in directories,
                        "Invalid sync DB directory.")
                directories.add(name)
                continue
            require(entry.isfile() and re.fullmatch(r"[A-Za-z0-9@_+.:-]+/desc", name)
                    and 0 < entry.size <= 65536, "Invalid sync DB member.")
            records.add(name.removesuffix("/desc"))
            fields = db_fields(archive.extractfile(entry).read())
            package, = fields["%NAME%"]
            require(package in remaining, f"Unexpected {origin} package: {package}")
            remaining.remove(package)
            row = rows[package]
            require(name == f"{package}-{row['version']}/desc", "Sync DB package directory differs.")
            for field, key in (("NAME", "name"), ("VERSION", "version"), ("ARCH", "arch"),
                               ("FILENAME", "filename"), ("CSIZE", "size"), ("SHA256SUM", "sha256")):
                require(fields[f"%{field}%"] == [str(row[key])],
                        f"Sync DB {field} differs for {package}.")
            if origin != "bros":
                signature = row["signature"]
                raw = base64.b64decode(signature["base64"], validate=True)
                require(raw and hashlib.sha256(raw).hexdigest() == signature["sha256"]
                        and fields["%PGPSIG%"] == [signature["base64"]],
                        f"Sync DB signature differs for {package}.")
            else:
                require("%PGPSIG%" not in fields, "Unexpected BrOS package signature.")
    require(directories <= records, "Unexpected sync DB directory.")
    require(not remaining, f"Missing {origin} packages: {', '.join(sorted(remaining))}")


def make_generation(stage_fd, manifest, lock, target, server_root):
    """Stage only signed, exact-profile DBs under generation-specific repository names."""
    rows = closure(lock, manifest)
    databases = manifest["databases"]
    shape(databases, {row["origin"] for row in rows.values()}, "frozen database set")
    require(set(os.listdir(stage_fd)) == {"release.bundle", "lock.json", "bros-qoopa.pkg.tar.zst",
                                         *(f"{origin}.db" for origin in databases)},
            "Stage must contain only the authenticated transition inputs.")
    target.mkdir(mode=0o700)
    options = ["[options]", "Architecture = x86_64", "HoldPkg = pacman glibc",
               "CheckSpace", "SigLevel = Required DatabaseOptional TrustedOnly",
               "LocalFileSigLevel = Required TrustedOnly", "RemoteFileSigLevel = Required TrustedOnly"]
    repos = []
    for origin, pin in sorted(databases.items()):
        shape(pin, {"sha256", "size", "cache"}, "frozen DB pin")
        artifact(pin, 16 * 1024**2)
        cache = pin["cache"]
        require(isinstance(cache, list) and len(cache) <= 2 and all(isinstance(url, str)
                for url in cache) and len(cache) == len(set(cache)), "Invalid cache list.")
        for url in cache:
            if origin == "cachyos":
                allowed = url in {"https://archive.cachyos.org/archive/cachyos",
                                  "https://build.cachyos.org/repo/x86_64/cachyos"}
            else:
                allowed = origin != "bros" and re.fullmatch(
                    rf"https://archive\.archlinux\.org/repos/[0-9]{{4}}/[0-9]{{2}}/[0-9]{{2}}/{origin}/os/x86_64", url)
            require(allowed, "Frozen configuration contains an unapproved cache server.")
        repo = f"{target.name}-{origin}"
        path = target / f"{repo}.db"
        copy_input(stage_fd, f"{origin}.db", path, limit=pin["size"],
                   sha256=pin["sha256"], size=pin["size"])
        verify_database(path, origin, rows)
        path.chmod(0o444)
        repos.extend(["", f"[{repo}]", f"Server = {server_root.as_uri()}",
                      *(f"CacheServer = {url}" for url in cache)])
    dates = {url.split("/repos/")[1][:10] for origin, pin in databases.items()
             if origin in {"core", "extra", "multilib"} for url in pin["cache"]}
    require(len(dates) <= 1, "Arch cache dates must match across the frozen repositories.")
    config = target / "pacman.conf"
    config.write_text("\n".join([*options, *repos, ""]))
    config.chmod(0o444)
    target.chmod(0o555)
    return config


RESOLVER_FIELDS = {"depend": "DEPENDS", "optdepend": "OPTDEPENDS", "provides": "PROVIDES",
                   "conflict": "CONFLICTS", "replaces": "REPLACES", "group": "GROUPS"}


def payload_metadata(payload, *, house=False):
    """Read .PKGINFO and check archive member types."""
    process = subprocess.Popen(["/usr/bin/zstd", "-dcq", "--", str(payload)],
                               stdout=subprocess.PIPE, env={"PATH": "/usr/bin", "LC_ALL": "C"})
    fields = None
    names = set()
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for member in archive:
                name = member.name.removeprefix("./").rstrip("/")
                require(name not in names and name and
                        all(part not in {"", ".", ".."} for part in name.split("/"))
                        and (member.isdir() or member.isfile() or (house and member.issym()))
                        and (member.issym() or not (member.mode & 0o7022)) and not member.sparse
                        and member.pax_headers.keys() <= {"path", "linkpath", "size", "mtime", "atime", "ctime"},
                        f"Unsafe member in BrOS package archive: {name}")
                names.add(name)
                if name == ".PKGINFO":
                    require(member.isfile() and 0 < member.size <= 65536, "Invalid .PKGINFO.")
                    fields = {}
                    for line in archive.extractfile(member).read().decode().splitlines():
                        if line and not line.startswith("#"):
                            key, value = line.split(" = ", 1)
                            fields.setdefault(key, []).append(value)
                elif name.startswith("."):
                    require(name in {".BUILDINFO", ".MTREE"} and member.isfile(),
                            f"Unsupported BrOS package metadata: {name}")
        # Drain the decoder so truncation and invalid compressed trailers fail.
        while process.stdout.read(1024 * 1024):
            pass
        require(process.wait() == 0 and fields is not None, "Cannot read BrOS package metadata.")
    finally:
        if process.poll() is None:
            process.kill()
        process.stdout.close()
        process.wait()
    return fields


def inspect_payload(payload, package, database, *, stock="noctalia"):
    """Check archive identity and cross-check BrOS resolver metadata against .PKGINFO."""
    fields = payload_metadata(payload, house=stock != "noctalia")
    for field, key in (("pkgname", "name"), ("pkgver", "version"), ("arch", "arch")):
        require(fields.get(field) == [package[key]], f"BrOS package identity differs in {field}.")
    # A house build keeps the stock release it replaces and may carry its own
    # package release, as bros-limine 12.11.1-6 provides limine=12.11.1-1.
    provides = fields.get("provides") or []
    if stock == "sddm":
        require(package["name"] == "bros-sign-in" and provides == ["sddm=0.21.0-6", "display-manager"]
                and fields.get("replaces") == ["sddm"]
                and sorted(fields.get("backup", [])) == sorted(GREETER_DEFAULTS),
                "Front Door must preserve the stock display manager and sign-in configuration.")
        with tarfile.open(payload, "r|zst") as archive:
            defaults = {member.name.removeprefix("./"): hashlib.file_digest(archive.extractfile(member), "sha256").hexdigest()
                        for member in archive if member.name.removeprefix("./") in GREETER_DEFAULTS and member.isfile()}
        require(defaults == GREETER_DEFAULTS, "Front Door changed the stock PAM policy or display scripts.")
        provides = provides[:1]
    provided = provides[0].partition("=") if len(provides) == 1 else ("", "", "")
    release = package["version"].rpartition("-")[0]
    if stock == STOCK_COMPOSITOR:
        require(package["name"] == HALFPIPE and provides == ["hyprland=0.57.2-2", "wayland-compositor"]
                and fields.get("conflict") == fields.get("replaces") == [stock],
                "Halfpipe must replace stock Hyprland and provide its exact desktop interfaces.")
    else:
        require((provides == [f"{stock}={package['version']}"]
                 or (stock != "noctalia" and release and provided[:2] == (stock, "=")
                     and provided[2].rpartition("-")[0] == release))
                and fields.get("conflict") == [stock]
                and fields.get("replaces", []) in ([[stock]] if stock == "noctalia" else [[], [stock]]),
                f"{package['name']} must provide, conflict with, and replace only {stock}.")
    with tarfile.open(database) as archive:
        path = f"{package['name']}-{package['version']}/desc"
        record = next(member for member in archive if member.name.removeprefix("./") == path)
        desc = db_fields(archive.extractfile(record).read())
    for key, label in RESOLVER_FIELDS.items():
        require(sorted(fields.get(key, [])) == sorted(desc.get(f"%{label}%", [])),
                f"BrOS sync DB and archive differ for {package['name']} in {key}.")

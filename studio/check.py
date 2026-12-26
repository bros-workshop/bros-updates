"""Read-only source coverage for BrOS customization options."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from functools import cache
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "lingo/lib"), str(ROOT / "welcome/lib")]
from lingo import catalog, coverage
from lingo.env import products
from welcome import model

KINDS = ("catalog", "setter", "sentence", "customize", "preview", "welcome", "retired", "reach")
LABELS = {
    "catalog": "Catalog", "setter": "Setter", "sentence": "Sentence",
    "customize": "Customize", "preview": "Preview", "welcome": "Welcome", "retired": "Retired keys", "reach": "Out of reach",
}
# These checked owner commands emit choices in a blank HOME without applying settings.
MEDIA_PROVIDERS = {
    ("bro", "boombox", "list", "--json"),
    ("bro", "boombox", "list", "--chimes"),
    ("bro", "boombox", "list", "--welcome-chimes"),
    ("bro", "deck", "list", "--json"),
    ("bro", "plasma", "looks", "--json"),
    ("bro", "wallpaper", "list", "--json"),
    *(("bro", "wallpaper", "list", "--json", "--group", group) for group in ("collection", "yours")),
    *(("bro", "wallpaper", "choices", kind) for kind in ("mode", "colors", "follow-deck")),
}
MEDIA = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg", ".mp4", ".webm"}


def read(path):
    return json.loads(path.read_text())


def reason(value):
    return isinstance(value, str) and bool(value.strip())


def preview_exemption(value):
    return isinstance(value, str) and value.startswith("none:") and bool(value[5:].strip())


def argv(value):
    return isinstance(value, list) and len(value) >= 2 and all(
        isinstance(word, str) and word.strip() for word in value
    ) and value[0] == "bro"


def command_checker(cat):
    aliases = coverage._primary(cat)

    command_paths = {item["path"] for item in cat.of_kind("command")}
    parents = {path.rsplit(" ", 1)[0] for path in command_paths if " " in path}

    def known(words, *, setter=False):
        if not words:
            return False
        original = words[0]
        primary = aliases.get(original, original)
        move = cat.command(primary)
        executable = move.get("exe", primary) if move else primary
        if not any(catalog.command_exists(s) for s in (original, primary, executable)):
            return False
        for size in range(len(words), 0, -1):
            path = " ".join([primary, *words[1:size]])
            entry = cat.command(path)
            if not entry or entry.get("planned"):
                continue
            if size == len(words) - 1 and words[-1].startswith("--"):
                if any(flag["name"] == words[-1] for flag in entry["flags"]):
                    return True
            if not setter or entry.get("safety") in {"changes", "careful"}:
                # A root entry alone cannot validate a subcommand.
                if size == len(words) or path not in parents:
                    return True
        return False

    return known


def raw_options(page):
    for section in page["sections"]:
        yield from section.get("options", [])


def source_pages():
    base = ROOT / "topshelf/plugin/assets/customize"
    layers = [sorted(base.glob("*.json")),
              sorted((ROOT / "welcome/data/pages").glob("*.json")),
              sorted(ROOT.glob("*/customize/*.json"))]
    all_pages = []
    for layer in layers:
        for path in layer:
            page = read(path)
            if page.get("contract") not in (1, 2) or not isinstance(page.get("id"), str):
                raise ValueError(f"{path.relative_to(ROOT)} has an invalid Customize contract")
            if not isinstance(page.get("store"), dict) or not isinstance(page.get("sections"), list):
                raise ValueError(f"{path.relative_to(ROOT)} must define a store and sections")
            all_pages.append((path, page))
    return all_pages


def bouncer_page(fallback):
    """Read keys directly from Bouncer's C generator, with its shipped page for additional fields."""
    generator = ROOT / "bouncer/src/customize.c"
    code = generator.read_text()
    groups = re.findall(r"struct cz_option\s+(O_\w+)\[\]\s*=\s*\{(.*?)^\};", code, re.M | re.S)
    sections = re.search(r"struct cz_section SECTIONS\[\]\s*=\s*\{(.*?)^\};", code, re.M | re.S)
    if not sections or not groups:
        raise ValueError("could not read Bouncer's Customize generator")
    active = set(re.findall(r"\bO_\w+", sections[1]))
    previous = {opt["key"]: opt for opt in raw_options(fallback)}
    choice_groups = {
        group: re.findall(r'^\s*\{"([^"]+)",\s*"((?:\\.|[^"\\])*)"', body, re.M)
        for group, body in re.findall(r"struct cz_choice\s+(C_\w+)\[\]\s*=\s*\{(.*?)^\};", code, re.M | re.S)
    }
    options = []
    option_row = re.compile(
        r'^\s*\{"([^"]+)",\s*"(?:\\.|[^"\\])*",\s*"(?:\\.|[^"\\])*",\s*"([^"]+)"'
        r',\s*"(?:\\.|[^"\\])*",\s*\w+,\s*\w+,\s*(C_\w+|NULL),', re.M
    )
    for group, body in groups:
        if group not in active:
            continue
        for key, kind, choice_group in option_row.findall(body):
            old = previous.get(key, {})
            option = {**old, "key": key, "type": kind}
            old_choices = {choice["value"]: choice for choice in old.get("choices", [])}
            if choice_group != "NULL":
                option["choices"] = [
                    {**old_choices.get(value, {}), "value": value, "label": label}
                    for value, label in choice_groups[choice_group]
                ]
            options.append(option)
    # The per-monitor editor is emitted separately from the static choice arrays.
    if "json_object_array_add(opts, output_option())" in code and "outputs" in previous:
        options.append(previous["outputs"])
    if not options:
        raise ValueError("Bouncer's Customize generator has no readable options")
    option_page = deepcopy(fallback)
    option_page["sections"] = [{"options": options}]
    return generator, option_page


def contrast(color, ground="#081322"):
    """How well a color reads as text on Studio's own ground, by the usual 1 to 21 scale."""
    def light(code):
        parts = [int(code[n:n + 2], 16) / 255 for n in (1, 3, 5)]
        return sum(weight * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
                   for weight, c in zip((0.2126, 0.7152, 0.0722), parts))
    high, low = sorted((light(color), light(ground)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def out_of_reach(page, pages):
    """Yield (key, detail) for each setting a person could not get to, or could not tell apart once there.

    Every setting is reachable: in front while the current pick uses it, in the closed group at the end while
    it does not. A setting hidden outright, or tied to a pick that does not exist, is in neither."""
    options = {opt["key"]: opt for opt in raw_options(page)}
    marks = set(re.findall(r"\w+(?=:0x)", (ROOT / "studio/ui/adaptive/Mark.qml").read_text())) | {"blossom", "dust", "glitch", "hole"}

    def tied(rule, key):
        parent = options.get(rule.get("key")) if isinstance(rule, dict) else None
        if parent is None:
            yield key, f"{page['id']} ties it to a setting that is not on the page"
            return
        values = rule.get("values", [rule.get("value")])
        known = [True, False] if parent.get("type") == "toggle" else [c.get("value") for c in parent.get("choices", [])]
        if parent.get("choices_from") is None and (not values or any(v not in known for v in values)):
            yield key, f"{page['id']} ties it to a choice {parent['key']} does not have"

    borrowed = page.get("borrow", [])
    titles = [section.get("title") for section in page.get("sections", []) + borrowed]
    for thing in [page, *page.get("sections", []), *options.values()]:
        if thing.get("window", "studio") not in ("studio", "toggles"):
            yield thing.get("key", page["id"]), "`window` is studio or toggles"
        there, _, key = str(thing.get("see", "@")).partition(".")
        if not there.startswith("@") and (there not in pages or key and not any(
                key == opt["key"] for opt in raw_options(pages[there]))
                and not any(key == f"{b['page']}.{k}" for b in pages[there].get("borrow", []) for k in b["keys"])):
            yield thing.get("key", page["id"]), f"`see` names {thing['see']}, which is not there"
    for section in borrowed:
        if "after" in section and section["after"] not in titles:
            yield page["id"], f"nothing on the page is called {section['after']}"
    for section in page.get("sections", []) + borrowed:
        rows = [f"{section['page']}.{key}" for key in section["keys"]] if section in borrowed else \
            [opt["key"] for opt in section.get("options", []) if isinstance(opt, dict)]
        if section in borrowed:
            lender = {opt["key"] for opt in raw_options(pages[section["page"]])} if section["page"] in pages else set()
            for key in section["keys"]:
                if key not in lender:
                    yield key, f"{page['id']} borrows it from {section['page']}, which does not have it"
        if "for" in section and rows:
            yield from tied(section["for"], rows[0])
    for key, opt in options.items():
        if "for" in opt:
            yield from tied(opt["for"], key)
        if "more" in opt and options.get(opt["more"], {}).get("type") != "action":
            yield key, f"`more` names {opt['more']}, which is not a button of {page['id']}"
        if opt.get("listed") is False and (opt.get("opens") not in options or "listed" in options[opt["opens"]]):
            yield key, f"{page['id']} gives it no line, and `opens` names none that has one"
        if "visible_when" in opt:
            yield key, f"{page['id']} hides it; use `for`, which tucks it away and leaves it in the list"
        for choice in opt.get("choices", []):
            mark, color = choice.get("mark"), choice.get("color")
            if mark is not None and mark not in marks:
                yield key, f"{choice_name(choice)} has no symbol called {mark}"
            if (mark is None) != (color is None):
                yield key, f"{choice_name(choice)} needs both a symbol and a color"
            if color is not None and (not re.fullmatch(r"#[0-9a-f]{6}", color) or contrast(color) < 4.5):
                yield key, f"{choice_name(choice)} needs a color that reads on Studio's background"
    if "try_on" in page and not (page["try_on"] and all(reason(word) for word in page["try_on"])):
        yield page["id"], "`try_on` must be the owner's command"
    if page.get("mirror") and "try_on" not in page:
        yield page["id"], "the opening to the desktop shows nothing without `try_on`"
    # What a page that is tried on as an outfit names: its picks, its stage, and what each setting does there.
    named = [("pinned", key) for key in page.get("pinned", [])]
    named += [("stage", key) for key in page.get("stage", {}).get("lines", [])]
    named += [("action_page", key) for key in page.get("action_page", {}).get("cards", [])]
    named += [("with", home["with"]) for home in [*page.get("sections", []), *options.values()] if "with" in home]
    lent = {f"{b['page']}.{key}" for b in borrowed for key in b["keys"]}
    for field, key in named:
        if key not in options and key not in lent:
            yield key, f"{page['id']} names it in `{field}`, and it is not on the page"
    if plan := page.get("action_page"):
        signs = re.search(r"shapes: (\[.*\])", (ROOT / "studio/ui/adaptive/Prism.qml").read_text())[1]
        if plan.get("sign") not in json.loads(signs):
            yield page["id"], f"there is no sign called {plan.get('sign')}"
        for key in plan["cards"]:
            there, _, own = key.partition(".")
            opt = options.get(key) or next((o for o in raw_options(pages.get(there, {"sections": []})) if o["key"] == own), {})
            if opt.get("type") != "action" or opt.get("mark", page["id"]) not in marks:
                yield key, "a card is an action, with a symbol from Mark.qml"
    if plan := page.get("own_page"):
        builds = re.search(r"sourceComponent:\(\{(.*?)\}\)", (ROOT / "studio/ui/StudioEditor.qml").read_text())[1]
        if plan.get("build") not in re.findall(r"(\w+):", builds):
            yield page["id"], f"there is no page build called {plan.get('build')}"
    if "stage" in page and "try_on" not in page:
        yield page["id"], "the stage shows nothing without `try_on`"
    for home in [page, *page.get("sections", []), *options.values()]:
        if home.get("plays", "") not in ("", "open", "close", "swoop", "turn"):
            yield home.get("key", page["id"]), f"no stage plays {home['plays']!r}"


def media_exists(path, source):
    if not isinstance(path, str) or not path:
        return False
    name = Path(path.replace("{root}", str(ROOT), 1))
    if name.suffix.lower() not in MEDIA:
        return False
    candidates = [name] if name.is_absolute() else [base / name for base in source.parents[:3]]
    return any(path.resolve().is_relative_to(ROOT) and path.is_file() and path.stat().st_size > 0
               for path in candidates)


@cache
def query_provider(words):
    sound_list = (len(words) == 5 and words[:4] == ("bro", "boombox", "list", "--sounds")
                  and re.fullmatch(r"[a-z][a-z-]*", words[-1]))
    if words not in MEDIA_PROVIDERS and not sound_list:
        return []
    with tempfile.TemporaryDirectory(prefix="studio-check-") as temp:
        home = Path(temp)
        env = {"HOME": temp, "PATH": "/usr/bin:/bin", "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_NO_LIVE": "1",
               "PYTHONDONTWRITEBYTECODE": "1"}
        env.update({f"XDG_{name}_HOME": str(home / name.lower()) for name in ("CONFIG", "DATA", "CACHE", "STATE")})
        runtime = home / "runtime"
        runtime.mkdir(mode=0o700)
        env["XDG_RUNTIME_DIR"] = str(runtime)
        try:
            run = subprocess.run([str(ROOT / "bin/bro"), *words[1:]], env=env, cwd=home, check=True,
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
            data = json.loads(run.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return []
    if isinstance(data, dict):
        data = data.get("items", data.get("decks"))
    return data if isinstance(data, list) else []


def provider_choices(provider, source):
    if not isinstance(provider, dict) or not argv(provider.get("argv")):
        return
    image = provider.get("image")
    image_field = provider.get("image_field")
    for item in query_provider(tuple(provider["argv"])):
        if not isinstance(item, dict) or item.get("error"):
            continue
        value = item.get(provider.get("value", "value"))
        if value is None:
            continue
        label = item.get(provider.get("label", "label"))
        directory = Path(item["path"]).parent if isinstance(item.get("path"), str) else source.parent
        asset = item.get(image_field)
        if isinstance(asset, str) and asset:
            asset = str(directory / asset)
        elif isinstance(image, str):
            asset = image.replace("{dir}", str(directory))
        yield {"value": value, "label": label, "preview": {"image": asset}}


MEDIA_FIELDS = ("image", "idle", "strip", "detail", "loop", "anim", "animation", "reel")


def has_media(preview, source):
    return isinstance(preview, dict) and any(media_exists(preview.get(field), source)
                                             for field in MEDIA_FIELDS)


def preview_subjects(option, source, setting_preview=None):
    choices = list(provider_choices(option.get("choices_from"), source)) or option.get("choices") or []
    # The owner's own drawing shows every choice.
    own = option.get("preview")
    drawn = isinstance(own, dict) and str(own.get("stage")).endswith(".qml") and (ROOT / own["stage"]).is_file()
    for choice in choices or [None]:
        preview = choice.get("preview") if choice is not None else option.get("preview")
        exemption = next((item[5:].strip() for item in (preview, option.get("preview"), setting_preview)
                          if preview_exemption(item)), None)
        yield choice, drawn or has_media(preview, source), exemption


def preview_gaps(option, source, setting_preview=None):
    """Legacy source-media check used by callers without runtime evidence."""
    return [choice for choice, media, exemption in preview_subjects(option, source, setting_preview)
            if not media and not exemption]


PREVIEW_LABELS = {
    "missing_media": "missing media",
    "unverified_runtime": "runtime candidates needing evidence",
    "verified_runtime": "historically verified runtime previews",
    "intentional_nonvisual": "documented nonvisual choices",
    "owner_exemption": "other owner exemptions",
    "deck_authoring": "deck authoring fields",
    "linked_controls": "keys covered by existing controls",
    "shipped_media": "shipped media only",
}

EVIDENCE_SCOPE = ("Runtime verification uses recorded Studio captures at 1280×720 and 900×600, "
                  "matched by page, control and choice. Numeric matches cover the recorded sample. "
                  "The source scan reports available shipped media and outstanding evidence separately.")


def sound_capture_pair(paths):
    """Join recorded subjects across sizes, retaining the input/output identity."""
    reports = {}
    for path in paths:
        report = read(path)
        size = report["size"]
        if (report["method"] != "owner-pcm-window-v1" or report["active_pack"] != "off"
                or size not in {"1280x720", "900x600"} or not path.name.startswith(f"r2-{size}-")):
            raise ValueError("unexpected sound evidence fixture")
        rows = [dict(zip(report["columns"], row, strict=True)) for row in report["rows"]]
        subjects = {(row["key"], row["value"]): row for row in rows}
        if len(rows) != len(subjects):
            raise ValueError("duplicate sound evidence subject")
        reports[size] = subjects
    if reports.keys() != {"1280x720", "900x600"}:
        raise ValueError("sound evidence requires both window sizes")
    full, small = reports["1280x720"], reports["900x600"]
    matches = {}
    assets = {}

    for key, value in full.keys() & small.keys():
        pair = [full[key, value], small[key, value]]
        a, b = pair
        if any(a[field] != b[field] for field in ("owner_asset", "input_sha256", "stage_file_sha256", "duration_ms")):
            continue
        if any(not re.fullmatch(r"[0-9a-f]{64}", row[field]) for row in pair
               for field in ("stage_file_sha256", "window_crop_sha256")):
            continue
        if any(row["held_ms"] < 3000 or not 0 <= row["ready_ms"] <= row["held_ms"]
               or not 0 <= row["pixel_error_fraction"] <= .025 for row in pair):
            continue
        source = (ROOT / "boombox" / a["owner_asset"]).resolve()
        if source not in assets:
            assets[source] = (hashlib.sha256(source.read_bytes()).hexdigest()
                              if source.is_relative_to((ROOT / "boombox").resolve()) and source.is_file() else None)
        if assets[source] != a["input_sha256"]:
            continue
        observed = ("Silent Off choice and owner poster" if (key, value) == ("pack", "off")
                    else f'Waveform of {a["owner_asset"]} ({a["duration_ms"]} ms), active pack Off')
        matches["boombox", key, json.dumps(value)] = {
            "observed": observed, "captures": [f"studio/{p.parent.name}/{p.name}" for p in paths],
            "input_sha256": a["input_sha256"], "stage_file_sha256": a["stage_file_sha256"]}
    return matches


def sound_control_pair(paths):
    reports = {}
    for path in paths:
        report = read(path)
        size = report["size"]
        if report["method"] != "boombox-control-window-v1" or not path.name.startswith(f"r2-{size}-"):
            raise ValueError("unexpected control evidence")
        by_key = defaultdict(dict)
        for row in report["records"]:
            states = by_key[row["key"]]
            candidate = json.dumps(row["value"])
            if candidate in states:
                raise ValueError("duplicate control evidence")
            states[candidate] = row
        reports[size] = by_key
    full, small = reports["1280x720"], reports["900x600"]
    matches = {}
    for key in full.keys() & small.keys():
        wanted = ([20, 0, 25, 50, 100] if key == "volume" else
                  ["", "folder", "missing"] if key == "import-directory" else
                  ["", "file", "missing", "invalid"] if key == "custom-login" else
                  ["", "file"] if key.startswith("custom-") else [True, False])
        states = set(map(json.dumps, wanted))
        if full[key].keys() != states or small[key].keys() != states:
            continue
        checked = []
        for candidate in wanted:
            a, b = [rows[key][json.dumps(candidate)] for rows in (full, small)]
            if not all(re.fullmatch("[0-9a-f]{64}", r["crop"]) and r["observed_ms"] >= 600 for r in (a, b)):
                break
            if any(a.get(f) != b.get(f) for f in ("play", "asset", "input", "source", "caption")):
                break
            if "asset" in a:
                asset = (ROOT / "boombox" / a["asset"]).resolve()
                if (not asset.is_relative_to((ROOT / "boombox").resolve()) or not asset.is_file()
                        or hashlib.sha256(asset.read_bytes()).hexdigest() != a["input"]
                        or not re.fullmatch("[0-9a-f]{64}", a["source"])
                        or any(not 0 <= r["pixel_error"] <= .025 for r in (a, b))):
                    break
            elif not a.get("caption") or a["play"]:
                break
            checked.append(candidate)
        if checked == wanted:
            matches["boombox", key, "null"] = {
                "observed": f"Glass test fixture, visible control states {json.dumps(checked)}",
                "captures": [f"studio/{p.parent.name}/{p.name}" for p in paths]}
    return matches


def runtime_evidence():
    # Both trees use the same public receipts. Private captures cover additional controls.
    studio = ROOT / "studio"
    matches = capture_matches(studio / "shots", studio / "preview-evidence.json")
    matches.update(capture_matches(studio / "receipts", studio / "receipts/index.json"))
    return matches


def capture_matches(shots, manifest):
    matches = {}
    if not manifest.is_file():
        return matches
    for row in read(manifest):
        captures = row["captures"]
        if any(Path(name).name != name for name in captures):
            raise ValueError("expected capture filenames within the evidence directory")
        if len(captures) != 2 or not all(any(name.startswith((size + "-", "r2-" + size + "-"))
                                             for name in captures) for size in ("1280x720", "900x600")):
            raise ValueError("expected two distinct Studio capture sizes")
        if all((shots / name).is_file() and hashlib.sha256((shots / name).read_bytes()).hexdigest() == digest
               for name, digest in captures.items()):
            if row.get("method") == "boombox-control-window-v1" and row["page"] == "boombox":
                matches.update(sound_control_pair([shots / name for name in captures]))
                continue
            if row.get("method") == "owner-pcm-window-v1" and row["page"] == "boombox":
                matches.update(sound_capture_pair([shots / name for name in captures]))
                continue
            if shots.name == "receipts" and (
                    (row["page"], row["key"], row["value"]) != ("workspaces", "count", None)
                    or set(captures) != {"1280x720-workspace-count.png", "900x600-workspace-count.png"}):
                raise ValueError("unexpected Studio receipt")
            matches[row["page"], row["key"], json.dumps(row["value"])] = {
                "observed": row["observed"], "captures": [f"studio/{shots.name}/{name}" for name in captures]}
    return matches


def runtime_candidate(page, option, sound_events):
    provider = option.get("choices_from")
    words = provider.get("argv") if isinstance(provider, dict) else None
    if page == "boombox":
        key = option["key"]
        if (key.removeprefix("custom-") in sound_events
                or key in {"volume", "enabled", "import-directory"}):
            return "sound control stage"
        if argv(words) and words[:3] == ["bro", "boombox", "list"]:
            return "sound waveform"
    if option.get("type") in {"number", "slider"}:
        return "numeric preview"
    if page == "bouncer" and option.get("try") is not False:
        return "lock preview"
    return None


def choice_name(choice):
    value = json.dumps(choice["value"], ensure_ascii=False)
    label = choice.get("label")
    if isinstance(label, str) and label:
        return f"{label} (value `{value}`)"
    return f"value `{value}`"


def audit(previews=None):
    evidence = runtime_evidence()
    if previews is None:
        previews = []
    policy = tomllib.loads((ROOT / "studio/options.toml").read_text())
    cat = catalog.load(use_cache=False)
    known = command_checker(cat)
    declared = {entry["key"]: entry for entry in cat.of_kind("setting")}
    settings = {row["key"]: row for row in coverage.settings(cat)}
    sentences = coverage.report(cat)
    missing_sentences = {row["key"] for row in sentences["missing_settings"]}
    phrases = coverage.grammar.phrases(cat)
    aliases = coverage._primary(cat)
    deck_targets = {template for template, _, _ in coverage._deck_targets(phrases, aliases)}
    phrase_runs = [coverage._run_words(phrase) for phrase in phrases if phrase.run]
    exempt_sentences = dict(sentences["exempt"])
    migrations = policy.get("retired", {})
    uncataloged = policy.get("uncataloged", {})
    command_controls = policy.get("command_control", {})
    authored = set(policy.get("deck_authoring", {}).get("fields", []))
    covered_by = policy.get("covered_by", {})
    findings = set()
    owners = {key: row["owner"] for key, row in settings.items() if row["owner"]}

    exemptions = {}
    for path in sorted(ROOT.glob("*/customize-exemptions.toml")):
        for entry in tomllib.loads(path.read_text()).get("exemption", []):
            key, kind, explanation = entry["key"], entry["surface"], entry["reason"]
            if not reason(key) or kind not in KINDS or not reason(explanation):
                raise ValueError(f"{path}: expected a key, a known surface and a nonempty reason")
            exemptions[path.parent.name, key, kind] = explanation

    def owner_for(key):
        prefix = key.split(".")[0]
        return owners.get(key) or policy.get("owner", {}).get(prefix, prefix)

    def add(key, kind, detail, owner=None):
        owner = owner or owner_for(key)
        if (owner, key, kind) not in exemptions:
            findings.add((owner, key, kind, detail))

    def inspect_preview(key, page, option, path, setting_preview=None):
        owner = owner_for(key)
        for choice, media, exemption in preview_subjects(option, path, setting_preview):
            value = choice["value"] if choice is not None else None
            target = f"{page}.{option['key']}" if page else key
            if choice is not None:
                target += f" choice {choice_name(choice)}"
            record = {"owner": owner, "key": key, "subject": target, "page": page,
                      "control": option.get("key"), "value": value, "source_media": media}
            match = evidence.get((page, option.get("key"), json.dumps(value)))
            exception = exemptions.get((owner, key, "preview"))
            if match:
                record.update(status="verified_runtime", **match)
                declared = (choice if choice is not None else option).get("preview")
                if not media and isinstance(declared, dict) and any(declared.get(f) for f in MEDIA_FIELDS):
                    add(key, "preview", f"{target} has historical runtime evidence but its declared media is missing")
            elif exemption:
                record.update(status="intentional_nonvisual", reason=exemption)
            elif media:
                record.update(status="shipped_media")
            elif exception:
                record.update(status="owner_exemption", reason=exception)
            elif candidate := runtime_candidate(page, option, sound_events):
                record.update(status="unverified_runtime", reason=candidate)
                add(key, "preview", f"{target} needs subject-matched {candidate} evidence or a shipped asset")
            else:
                record.update(status="missing_media")
                add(key, "preview", f'{target} needs a rendered asset or `preview = "none: <reason>"`')
            previews.append(record)

    all_pages = source_pages()
    effective = {page["id"]: (path, page) for path, page in all_pages}
    if "bouncer" in effective:
        effective["bouncer"] = bouncer_page(effective["bouncer"][1])
    sound_events = set()
    if "boombox" in effective:
        for opt in raw_options(effective["boombox"][1]):
            provider = opt.get("choices_from", {})
            words = provider.get("argv") if isinstance(provider, dict) else None
            if argv(words) and len(words) == 5 and words[:4] == ["bro", "boombox", "list", "--sounds"]:
                sound_events.add(words[-1])
    page_options = {}
    views = defaultdict(list)
    for page_id, (path, page) in effective.items():
        for opt in raw_options(page):
            if opt.get("type") == "action":
                continue
            key = opt["key"]
            if page.get("contract") == 2 and str(opt.get("control", "")).startswith("none: "):
                continue
            if (page_id, key) in page_options:
                add(key, "customize", f"duplicate option on {page_id}", path.relative_to(ROOT).parts[0])
            page_options[page_id, key] = opt
            identity = f"{page_id}.{key}"
            prefix = page["store"].get("setting_prefix") or page["store"].get("deck_key")
            setting = policy.get("page_key", {}).get(identity, f"{prefix}.{key}" if prefix else key)
            if opt.get("type") == "readonly" and setting not in settings and setting not in declared and setting not in uncataloged:
                continue
            views[setting].append((path, page, opt))
            owners.setdefault(setting, path.relative_to(ROOT).parts[0])

    sources = {name: entry for name, (_, entry) in effective.items()}
    # Check shadowed files as well. They are shipped or consumed if the owner has not installed its page.
    for path, page in all_pages:
        for opt in raw_options(page):
            identity = f"{page['id']}.{opt['key']}"
            if identity in migrations:
                add(identity, "retired", f"{path.relative_to(ROOT)} still declares it; use {migrations[identity]}",
                    effective[page["id"]][0].relative_to(ROOT).parts[0])

        # The program that draws inside the page, and sliders whose notches are listed.
        if "guest" in page and not (argv(page["guest"]) and page["guest"][0] == "bro"):
            add(page["id"], "customize", "`guest` is the page's own `bro` command, as a list of words", path.relative_to(ROOT).parts[0])
        for opt in raw_options(page):
            stops = opt.get("stops")
            if stops is not None and not (
                    isinstance(stops, list) and len(stops) > 1 and len(set(stops)) == len(stops)
                    and all(type(n) in (int, float) and opt["min"] <= n <= opt["max"] for n in stops)
                    and opt.get("default") in stops and [n for n in stops if n] == sorted(n for n in stops if n)):
                add(f"{page['id']}.{opt['key']}", "customize", "`stops` rise from `min` to `max` and hold the default. Only 0 may come last",
                    path.relative_to(ROOT).parts[0])
        for key, detail in out_of_reach(page, sources):
            add(key, "reach", detail, path.relative_to(ROOT).parts[0])

    chapters = model.chapters()
    routed = {chapter for route in chapters["routes"].values() for chapter in route}
    local_options = set()
    linked = set()
    first_run = set(policy.get("first_run", {}).get("required", []))
    first_run.update(key for key, entry in declared.items() if entry.get("first_run") is True)
    for chapter in chapters["chapters"]:
        for opt in chapter.get("options", []):
            name = f"{chapter['id']}.{opt['id']}"
            source = opt.get("source")
            if not source:
                deck_key = opt.get("deck_key")
                local = opt.get("local")
                if chapter["id"] in routed:
                    if isinstance(local, str) and not opt.get("set_many"):
                        local_options.add(f"welcome.{local}")
                    elif deck_key and not local:
                        first_run.add(deck_key)
                continue
            pair = (source["page"], source["key"])
            identity = ".".join(pair)
            if identity in migrations:
                add(identity, "retired", f"Welcome {name} still sources it; use {migrations[identity]}", pair[0])
            if pair not in page_options:
                add(identity, "welcome", f"Welcome {name} points to a missing Customize option", pair[0])
                continue
            if chapter["id"] in routed:
                linked.add(pair)
            allowed = {choice.get("value") for choice in page_options[pair].get("choices", [])}
            # Generated pages can get additional choices from the renderer; only check static choices.
            if pair[0] != "bouncer" and allowed and opt.get("only"):
                invalid = set(opt["only"]) - allowed
                if invalid:
                    add(identity, "welcome", f"Welcome {name} has unavailable choices: {', '.join(sorted(invalid))}",
                        pair[0])

    keys = set(settings) | set(views) | first_run | local_options | set(uncataloged) | set(command_controls)
    for key in sorted(keys):
        row = settings.get(key, {})
        entry = declared.get(key, {})
        controls = views[key]
        action = command_controls.get(key)
        if action:
            if not cat.command(action) or not known(action.split(), setter=True):
                add(key, "catalog", f"declare the owning command {action}")
        elif not entry:
            add(key, "catalog", "declare the setting in the owning Lingo catalog")
        command = action or row.get("command") or uncataloged.get(key, {}).get("command")
        has_setter = (command and known(command.split(), setter=True)) or (
            known(["deck", "set"], setter=True) and (
                row.get("in_schema") or (not row.get("waiting") and key in deck_targets)
            )
        )
        author_reason = row.get("no_sentence") if key in authored and row.get("in_schema") else None
        if not controls and not has_setter and not author_reason:
            add(key, "setter", row.get("waiting") or "no known validated setter")
        if row:
            has_sentence = key not in missing_sentences and not row.get("waiting")
        else:
            has_sentence = command and any(coverage._cmd_match(run, command.split()) for run in phrase_runs)
        if not has_sentence and not reason(exempt_sentences.get(key)):
            add(key, "sentence", "add a natural sentence that targets the setting")
        linked_keys = covered_by.get(key, [])
        has_linked_controls = linked_keys and all(views.get(target) for target in linked_keys)
        if not controls and (author_reason or has_linked_controls):
            previews.append({"owner": owner_for(key), "key": key, "subject": key, "page": None,
                             "control": None, "value": None, "source_media": False,
                             "status": "deck_authoring" if author_reason else "linked_controls",
                             "reason": author_reason or ", ".join(linked_keys)})
        elif not controls:
            add(key, "customize", "add an entry to the owner’s Customize page")
            inspect_preview(key, None, {"preview": entry.get("preview")}, Path(entry.get("src") or ROOT))
        for path, page, opt in controls:
            setter = opt.get("set", page["store"].get("set"))
            commands = []
            if argv(setter):
                commands = [[word.replace("{key}", opt["key"]) for word in products.page_argv(setter)[1:]]]
                if len(setter) == 3 and setter[2] == "{value}":
                    commands = [[setter[1], str(choice["value"])] for choice in opt.get("choices", [])]
            if action and setter != ["bro", *action.split(), "{value}"]:
                add(key, "setter", f"{page['id']}.{opt['key']} must pass the chosen value to {action}")
            if opt.get("type") != "readonly" and (not commands or not all(known(words, setter=True) for words in commands)):
                add(key, "setter", f"{page['id']}.{opt['key']} needs a cataloged setter argv")
            inspect_preview(key, page["id"], opt, path, entry.get("preview"))
        if key in first_run and not any((page["id"], opt["key"]) in linked for _, page, opt in controls):
            add(key, "welcome", "source this first-run setting in a routed Welcome chapter")
    return len(keys), sorted(findings)


def report(total, findings, previews=None):
    by_owner = defaultdict(Counter)
    by_key = defaultdict(lambda: defaultdict(list))
    for owner, key, kind, detail in findings:
        by_owner[owner][kind] += 1
        by_key[owner][key].append((kind, detail))
    owners_label = "owner" if len(by_owner) == 1 else "owners"
    lines = [f"Scanned {total} options. Found {len(findings)} gaps across {len(by_owner)} {owners_label}.",
             "", "| Owner | " + " | ".join(LABELS[kind] for kind in KINDS) + " | Total |",
             "| " + " | ".join(["---", *(["---:"] * (len(KINDS) + 1))]) + " |"]
    for owner, counts in sorted(by_owner.items()):
        lines.append("| " + " | ".join([owner, *(str(counts[kind]) for kind in KINDS),
                                        str(counts.total())]) + " |")
    counts = Counter(kind for _, _, kind, _ in findings)
    lines.append("| **Total** | " + " | ".join([*(str(counts[kind]) for kind in KINDS),
                                               str(len(findings))]) + " |")
    if previews is not None:
        lines.extend(["", "## Preview evidence", "", preview_scope(previews), "", preview_summary(previews), ""])
        for row in previews:
            if row["status"] == "verified_runtime":
                lines.append(f"- {row['subject']} — {row['observed']} ({', '.join(row['captures'])})")
            elif row["status"] in {"intentional_nonvisual", "owner_exemption", "deck_authoring", "linked_controls"}:
                lines.append(f"- {row['subject']} — {PREVIEW_LABELS[row['status']]} — {row['reason']}")
    lines.extend(["", "## Findings by component"])
    for owner, keys in sorted(by_key.items()):
        lines.extend(["", f"### {owner}", ""])
        for key, gaps in sorted(keys.items()):
            lines.append(f"- `{key}`")
            for kind, detail in sorted(gaps, key=lambda gap: (KINDS.index(gap[0]), gap[1])):
                lines.append(f"  - **{LABELS[kind]}** — {detail}")
    return "\n".join(lines)


def preview_scope(previews):
    if any(row["status"] == "verified_runtime" for row in previews):
        return EVIDENCE_SCOPE
    return EVIDENCE_SCOPE + " No matching two-size runtime captures were available for this report."


def preview_summary(previews):
    counts = Counter(row["status"] for row in previews)
    return "Preview subjects: " + ", ".join(f"{count} {name}" for status, name in PREVIEW_LABELS.items()
                                           if (count := counts[status]))


def main():
    parser = argparse.ArgumentParser(prog="bro studio", description=__doc__)
    parser.add_argument("move", choices=["check"], nargs="?", default="check")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="print machine-readable findings")
    output.add_argument("--markdown", action="store_true", help="print the grouped gaps report")
    args = parser.parse_args()
    try:
        previews = []
        total, findings = audit(previews)
    except (OSError, ValueError, KeyError, TypeError, catalog.CatalogError) as exc:
        print(f"studio check: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"options": total, "count": len(findings), "findings": [
            dict(owner=owner, key=key, kind=kind, detail=detail) for owner, key, kind, detail in findings
        ], "preview_scope": preview_scope(previews), "previews": previews}, indent=2))
    elif args.markdown:
        print(report(total, findings, previews))
    else:
        counts = Counter(owner for owner, *_ in findings)
        print(preview_scope(previews))
        print(preview_summary(previews))
        previous = None
        for owner, key, kind, detail in findings:
            if owner != previous:
                print(f"\n{owner} ({counts[owner]} gaps)")
                previous = owner
            print(f"  {key} [{kind}] {detail}")
        print(f"studio check: {total} options, {len(findings)} gaps")
    return int(bool(findings))


if __name__ == "__main__":
    sys.exit(main())

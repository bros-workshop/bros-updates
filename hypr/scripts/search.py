#!/usr/bin/python
"""Quick search bar for Hyprland (SUPER + G).

A pill-shaped bar pops up; type and press Enter. The answer appears right in
the bar, which grows into a rounded card, so no browser needed:

  * plain query  -> a short overview of the top web results (DuckDuckGo results,
                    summarized by Claude Haiku if the `claude` CLI is signed in,
                    otherwise the best matching result shown as the answer)
  * ddg <query>  -> DuckDuckGo inline (older g and google aliases still work)
  * def <word>   -> an offline definition
  * etym <word>  -> a word origin, with Wiktionary fallback
  * wiki <query> -> the Wikipedia article, a paragraph at a time (↑↓ to read on;
                    "may refer to" pages list every choice, ↑↓ and Enter to pick one)
  * aw <query>   -> the first paragraph of the Arch Wiki article
  * yt <query>   -> YouTube's results as big thumbnails, ←→ to flip through, Enter to watch it in
                    a big player (player.py) that skips sponsor segments with SponsorBlock
  * bros: Halfpipe -> search release notes offline (bros: alone lists releases)
  * gh ...       -> straight to GitHub in the browser
  * remind me at 6 to call Mom, set a timer for ten minutes, show my alarms
                 -> set or shown right here (search_reminders.py). Nothing is looked up
  * ?            -> every prefix, straight away (↑↓ and Enter to pick one)

Prefixes live in ~/.config/hypr/search.toml. Enter on a web
answer opens the full search in the browser; Esc closes. Press SUPER + G again
to close it too.
"""

if __name__ == "__main__":
    from overlay_toggle import open_or_close
    _toggle = open_or_close("hypr-search")

import html
import json
from html.parser import HTMLParser
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import tomllib
import urllib.parse
import urllib.request
import warnings

import search_reminders
from word_lookup import define_answer, etymology_answer, strip_tags
from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

warnings.filterwarnings("ignore", category=DeprecationWarning)

APP_CLASS = "hypr-search"
CONFIG_PATH = Path(os.getenv("BROS_HOUSE") or Path.home()) / ".config/hypr/search.toml"
DEBUG = bool(os.environ.get("HYPR_SEARCH_DEBUG"))

WIDTH = 640          # logical px; the window rule in windowrules.lua uses the same numbers
PILL_H = 56
MAX_H = 440
ROUND_PILL, POWER_PILL = 28, 2      # a true capsule
ROUND_CARD, POWER_CARD = 22, 4      # relaxes into the desktop's squircle windows

UA_BROWSER = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
UA_API = "hypr-search/1.0 (personal desktop search bar; Hyprland)"

DEFAULT_CONFIG = """\
# Quick search bar (SUPER + G). Type a prefix and a space to send a search somewhere else,
# e.g. "wiki black holes". Edit freely; the bar reads this file every time it opens.
#
# answer = "overview"  : a short answer paragraph from the top web results
#          "wiki"      : the first paragraph of a MediaWiki article (set api = ".../api.php")
#          "videos"    : YouTube results as thumbnails to flip through with the arrow keys
#          "define"    : a definition from the offline dictionary on this machine (no internet needed)
#          "none"      : no answer in the bar; Enter goes straight to the browser
# open   = the page Enter opens in your browser ({q} is the query)
# badge / color : the little round icon (a letter and a color); "google" draws the G

default = "google"

# Who writes the overview paragraph: "auto" (Claude if the claude CLI is signed in,
# otherwise the best search result as-is), "claude", or "snippet" (never uses AI).
overview = "auto"

[engines.google]
name = "Google"
prefixes = ["ddg", "g", "google"]
answer = "overview"
open = "https://www.google.com/search?q={q}"
badge = "google"

[engines.wiki]
name = "Wikipedia"
prefixes = ["wiki", "wp"]
answer = "wiki"
api = "https://en.wikipedia.org/w/api.php"
open = "https://en.wikipedia.org/wiki/Special:Search?search={q}"
badge = "W"
color = "#f8f8f8"

[engines.archwiki]
name = "Arch Wiki"
prefixes = ["aw", "arch"]
answer = "wiki"
api = "https://wiki.archlinux.org/api.php"
open = "https://wiki.archlinux.org/index.php?search={q}"
badge = "A"
color = "#1793d1"

[engines.define]
name = "Dictionary"
prefixes = ["def", "define"]
answer = "define"
open = "https://en.wiktionary.org/wiki/{q}"
badge = "Aa"
color = "#ff5fa2"

[engines.etym]
name = "Etymology"
prefixes = ["etym", "etymology"]
answer = "etym"
open = "https://en.wiktionary.org/wiki/{q}#Etymology"
badge = "Et"
color = "#c4a46f"

[engines.youtube]
name = "YouTube"
prefixes = ["yt"]
answer = "videos"
open = "https://www.youtube.com/results?search_query={q}"
badge = "▶"
color = "#ff0033"

[engines.github]
name = "GitHub"
prefixes = ["gh"]
answer = "none"
open = "https://github.com/search?q={q}"
badge = "gh"
color = "#6e5494"

# The video player (Enter on a YouTube result) skips segments that SponsorBlock's viewers marked.
# Categories: sponsor, selfpromo, interaction (subscribe reminders), intro, outro, preview (recaps),
# filler (tangents), music_offtopic (non-music parts of music videos).
[sponsorblock]
enabled = true
skip = ["sponsor", "selfpromo", "interaction"]               # skipped automatically (U undoes it)
show = ["intro", "outro", "preview", "filler", "music_offtopic"]  # marked on the seek bar; S skips one
"""


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

@dataclass
class Engine:
    key: str
    name: str
    prefixes: list
    answer: str = "none"
    open: str = ""
    api: str = ""
    badge: str = ""
    color: str = "#888888"

    @property
    def inline_name(self):
        # The overview always uses web_results(). The configured engine opens in the browser.
        return "DuckDuckGo" if self.answer == "overview" else self.name

    def url(self, q):
        return self.open.replace("{q}", urllib.parse.quote_plus(q))


HISTORY = Engine("release-history", "BrOS releases", ["bros:"], "history", badge="B", color="#5eead4")


def release_matches(topic):
    """Read only the shipped archive. The topic never leaves this process."""
    root = search_reminders.root()
    if not root or not (root / "core/lib/whats_new.py").is_file():
        raise FileNotFoundError
    if "whats_new" not in sys.modules:
        sys.path.insert(0, str(root / "core/lib"))
    import whats_new
    query = " ".join(topic.lower().split())
    items = []
    for release in whats_new.history(root):
        excerpt = whats_new.search_notes(release["rows"], query) if query else release["preview"]
        if query and not excerpt:
            continue
        items.append(dict(title="BrOS " + release["tag"][1:], section="", rows=release["rows"],
                          desc=excerpt or "Notes unavailable"))
    return items


def load_config():
    """(engines by key, default engine, overview mode, problem text or None)."""
    problem = None
    if not CONFIG_PATH.exists():
        return load_config_defaults(None)
    try:
        cfg = tomllib.loads(CONFIG_PATH.read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        problem = f"search.toml has a mistake, using the built-in prefixes ({exc})"
        cfg = tomllib.loads(DEFAULT_CONFIG)
    engines = {}
    for key, e in (cfg.get("engines") or {}).items():
        if not isinstance(e, dict) or not e.get("open"):
            continue
        engines[key] = Engine(key=key, name=str(e.get("name", key)), prefixes=[str(p).lower() for p in e.get("prefixes", [key])],
                              answer=str(e.get("answer", "none")), open=str(e["open"]), api=str(e.get("api", "")),
                              badge=str(e.get("badge", key[:1].upper())), color=str(e.get("color", "#888888")))
    if not engines:
        return load_config_defaults("search.toml defines no engines, using the built-in ones")
    default = engines.get(cfg.get("default")) or next(iter(engines.values()))
    # Give the old built-in aliases a clear primary spelling. Leave custom
    # prefixes alone and never take a word another engine already owns.
    legacy = engines.get("google")
    if (legacy and legacy.answer == "overview" and legacy.prefixes == ["g", "google"]
            and not any("ddg" in e.prefixes for e in engines.values())):
        legacy.prefixes.insert(0, "ddg")
    return engines, default, str(cfg.get("overview", "auto")), problem


def load_config_defaults(problem):
    cfg = tomllib.loads(DEFAULT_CONFIG)
    engines = {k: Engine(key=k, name=e["name"], prefixes=e["prefixes"], answer=e["answer"], open=e["open"],
                         api=e.get("api", ""), badge=e.get("badge", ""), color=e.get("color", "#888888"))
               for k, e in cfg["engines"].items()}
    return engines, engines[cfg["default"]], cfg.get("overview", "auto"), problem


# --------------------------------------------------------------------------
# Fetching answers (all run in worker threads)
# --------------------------------------------------------------------------

def http_get(url, ua=UA_API, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def web_results(q, limit=8):
    """Top web results from DuckDuckGo's no-JavaScript page: [(title, url, snippet)]."""
    body = http_get("https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": q}), ua=UA_BROWSER).decode("utf-8", "replace")
    out = []
    for m in re.finditer(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</a>', body, re.S):
        href, title, snippet = m.groups()
        href = html.unescape(href)
        url = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
        if "duckduckgo.com/y.js" in url:  # ads
            continue
        out.append((strip_tags(title), url, strip_tags(snippet)))
        if len(out) >= limit:
            break
    return out


WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"


def wiki_results(q, limit=4):
    """Wikipedia's own search, used when web search is busy (DuckDuckGo rate-limits bursts)."""
    data = json.loads(http_get(WIKIPEDIA_API + "?" + urllib.parse.urlencode(
        {"action": "query", "format": "json", "formatversion": 2, "list": "search", "srsearch": q,
         "srlimit": limit, "srprop": "snippet"})))
    return [(h["title"], "https://en.wikipedia.org/wiki/" + urllib.parse.quote(h["title"].replace(" ", "_")),
             strip_tags(h.get("snippet", ""))) for h in (data.get("query") or {}).get("search") or []]


def domain(url):
    host = urllib.parse.urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def tidy_paragraph(text):
    text = re.sub(r"\s*\([^()]*(?:listen|pronunciation|/[^/]+/)[^()]*\)", "", text)  # drop pronunciation guides
    text = re.sub(r"\s*\(\s*[;,]?\s*\)", "", text)                                      # and the empty () they leave
    text = re.sub(r"\(\s*[;,]\s*", "(", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def article_url(api, title):
    return api.replace("api.php", "index.php") + "?" + urllib.parse.urlencode({"title": title})


SKIP_SECTIONS = {"see also", "references", "external links", "notes", "further reading", "bibliography",
                 "citations", "sources", "footnotes", "notes and references", "works cited"}
SKIP_NAMESPACES = {"help", "wikipedia", "special", "file", "image", "category", "template", "portal", "talk",
                   "user", "wiktionary", "wikt", "mediawiki", "module", "draft"}


class _ListParser(HTMLParser):
    """Pulls the choices out of a disambiguation page: [{title, desc, section}]."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items, self.stack, self.section, self.heading, self.skip = [], [], None, None, 0

    BLOCKS = ("style", "script", "div", "table")

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.skip:
            self.skip += tag in self.BLOCKS  # nested boxes inside a skipped one
            return
        cls = a.get("class") or ""
        if tag in ("style", "script") or (tag in ("div", "table") and any(
                c in cls for c in ("navbox", "sistersitebox", "side-box", "metadata", "shortdescription"))):
            self.skip = 1
            return
        if tag in ("h2", "h3"):
            self.heading = ""
        elif tag == "li":
            self.stack.append({"title": None, "text": "", "section": self.section})
        elif tag == "a" and self.stack and self.stack[-1]["title"] is None:
            href, title = a.get("href") or "", a.get("title") or ""
            ns = title.split(":", 1)[0].lower() if ":" in title else ""
            if title and href.startswith("/") and "redlink" not in href and "action=edit" not in href \
                    and ns not in SKIP_NAMESPACES:
                self.stack[-1]["title"] = title
                self.stack[-1]["link_text_start"] = len(self.stack[-1]["text"])

    def handle_endtag(self, tag):
        if self.skip:
            self.skip -= tag in self.BLOCKS
            return
        if tag in ("h2", "h3") and self.heading is not None:
            self.section, self.heading = re.sub(r"\s+", " ", self.heading).strip(), None
        elif tag == "li" and self.stack:
            it = self.stack.pop()
            if it["title"] and (self.section or "").lower() not in SKIP_SECTIONS:
                self.items.append(it)

    def handle_data(self, data):
        if self.skip:
            return
        if self.heading is not None:
            self.heading += data
        elif self.stack:
            self.stack[-1]["text"] += data


def disambiguation_items(api, title):
    page_html = (json.loads(http_get(api + "?" + urllib.parse.urlencode(
        {"action": "parse", "format": "json", "formatversion": 2, "page": title, "prop": "text",
         "disableeditsection": 1, "disabletoc": 1, "redirects": 1}))).get("parse") or {}).get("text") or ""
    parser = _ListParser()
    parser.feed(page_html)
    out, seen = [], set()
    for it in parser.items:
        text = re.sub(r"\s+", " ", it["text"]).strip()
        lead = text[it.get("link_text_start", 0):]
        desc = text
        # "Electronic health record, a digital record of…" -> title + "a digital record of…"
        for name in (it["title"], lead.split(",")[0]):
            if name and text.lower().startswith(name.lower()):
                desc = text[len(name):].lstrip(" ,–—-:")
                break
        if it["title"] in seen:
            continue
        seen.add(it["title"])
        out.append({"title": it["title"], "desc": desc, "section": it["section"]})
    return out


def article_paragraphs(api, title, limit=400):
    """Every prose paragraph of an article, as [(section or None, text)], stopping at See also/References."""
    data = json.loads(http_get(api + "?" + urllib.parse.urlencode(
        {"action": "query", "format": "json", "formatversion": 2, "titles": title, "redirects": 1,
         "prop": "extracts", "explaintext": 1, "exsectionformat": "wiki"})))
    pages = (data.get("query") or {}).get("pages") or []
    text = (pages[0].get("extract") or "") if pages else ""
    out, section = [], None
    if text:
        for line in text.split("\n"):
            line = line.strip()
            m = re.match(r"^(=+)\s*(.*?)\s*\1$", line)
            if m:
                section = m.group(2)
                if section.lower() in SKIP_SECTIONS:
                    break
                continue
            if len(line) >= 40:
                out.append((section, tidy_paragraph(line)))
    else:  # no TextExtracts (e.g. the Arch Wiki): walk the page's HTML
        page_html = (json.loads(http_get(api + "?" + urllib.parse.urlencode(
            {"action": "parse", "format": "json", "formatversion": 2, "page": title, "prop": "text",
             "disableeditsection": 1, "disabletoc": 1, "redirects": 1}))).get("parse") or {}).get("text") or ""
        for m in re.finditer(r"<(h[23])\b[^>]*>(.*?)</\1>|<p\b[^>]*>(.*?)</p>", page_html, re.S):
            if m.group(1):
                section = strip_tags(m.group(2))
                if section.lower() in SKIP_SECTIONS:
                    break
            else:
                para = strip_tags(m.group(3))
                if len(para) >= 40:
                    out.append((section, tidy_paragraph(para)))
    return out[:limit]


def wiki_answer(api, q):
    """The best-matching article's first paragraph, or the choices if it's a disambiguation page."""
    base = {"action": "query", "format": "json", "formatversion": 2, "prop": "extracts|pageimages|info|pageprops",
            "exintro": 1, "explaintext": 1, "redirects": 1, "inprop": "url", "piprop": "thumbnail", "pithumbsize": 320,
            "ppprop": "disambiguation"}
    # An article with exactly that name wins ("pacman" -> Pacman); otherwise ask the wiki's search.
    data = json.loads(http_get(api + "?" + urllib.parse.urlencode({**base, "titles": q})))
    pages = [x for x in (data.get("query") or {}).get("pages") or [] if not x.get("missing") and not x.get("invalid")]
    if not pages:
        data = json.loads(http_get(api + "?" + urllib.parse.urlencode(
            {**base, "generator": "search", "gsrsearch": q, "gsrlimit": 1})))
        pages = (data.get("query") or {}).get("pages") or []
    if not pages:
        return None
    p = pages[0]
    text = (p.get("extract") or "").strip()
    if "disambiguation" in (p.get("pageprops") or {}):
        items = disambiguation_items(api, p["title"])
        if items:
            return {"kind": "list", "title": p["title"], "intro": text.split("\n")[0] or f"{p['title']} may refer to:",
                    "items": items, "url": p.get("fullurl") or ""}
    if not text:
        # Wikis without the TextExtracts extension (e.g. the Arch Wiki): read the intro's HTML instead.
        parsed = json.loads(http_get(api + "?" + urllib.parse.urlencode(
            {"action": "parse", "format": "json", "formatversion": 2, "page": p["title"], "prop": "text",
             "section": 0, "redirects": 1, "disabletoc": 1})))
        page_html = (parsed.get("parse") or {}).get("text") or ""
        paras = [strip_tags(x) for x in re.findall(r"<p\b[^>]*>(.*?)</p>", page_html, re.S)]
        text = "\n".join(x for x in paras if len(x) > 40)
    paras = [x.strip() for x in text.split("\n") if x.strip()]
    first = paras[0] if paras else ""
    if len(first) < 140 and len(paras) > 1:
        first += " " + paras[1]
    first = tidy_paragraph(first)
    thumb = (p.get("thumbnail") or {}).get("source")
    return {"kind": "article", "title": p.get("title", q), "text": first, "url": p.get("fullurl") or "", "thumb": thumb}


def _yt_text(o):
    o = o or {}
    return o.get("simpleText") or "".join(r.get("text", "") for r in o.get("runs") or [])


def _yt_page(data):
    """Videos and the next-page token from a YouTube search response (page HTML data or a continuation)."""
    videos, token = [], None
    stack = [data]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            v = o.get("videoRenderer")
            if v and v.get("videoId"):
                thumbs = sorted((v.get("thumbnail") or {}).get("thumbnails") or [], key=lambda t: t.get("width", 0))
                live = any((b.get("metadataBadgeRenderer") or {}).get("style") == "BADGE_STYLE_TYPE_LIVE_NOW"
                           or (b.get("metadataBadgeRenderer") or {}).get("label") == "LIVE" for b in v.get("badges") or [])
                views = _yt_text(v.get("shortViewCountText")) or _yt_text(v.get("viewCountText"))
                if live:
                    views = _yt_text(v.get("viewCountText"))      # "3,338 watching"
                elif views and "view" not in views.lower():
                    views += " views"
                videos.append({
                    "id": v["videoId"], "title": _yt_text(v.get("title")), "channel": _yt_text(v.get("ownerText")),
                    "views": views, "age": _yt_text(v.get("publishedTimeText")), "live": live,
                    "length": "LIVE" if live else _yt_text(v.get("lengthText")),
                    "thumb": (thumbs[-1]["url"] if thumbs else f"https://i.ytimg.com/vi/{v['videoId']}/hqdefault.jpg"),
                    "url": f"https://www.youtube.com/watch?v={v['videoId']}"})
                continue
            lv = o.get("lockupViewModel")  # the newer layout YouTube is rolling out
            if lv and lv.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO" and lv.get("contentId"):
                videos.append(_yt_lockup(lv))
                continue
            c = o.get("continuationItemRenderer")
            if c:
                token = (((c.get("continuationEndpoint") or {}).get("continuationCommand") or {}).get("token")) or token
                continue
            stack.extend(reversed(list(o.values())))
        elif isinstance(o, list):
            stack.extend(reversed(o))
    return videos, token


def _yt_lockup(lv):
    vid = lv["contentId"]
    img = (lv.get("contentImage") or {}).get("thumbnailViewModel") or {}
    thumbs = sorted((img.get("image") or {}).get("sources") or [], key=lambda t: t.get("width", 0))
    badge, live = "", False
    stack = [img.get("overlays") or []]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            b = o.get("thumbnailBadgeViewModel")
            if b and b.get("text"):
                badge, live = b["text"], b.get("badgeStyle") == "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE"
                break
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
    meta = (lv.get("metadata") or {}).get("lockupMetadataViewModel") or {}
    rows = ((meta.get("metadata") or {}).get("contentMetadataViewModel") or {}).get("metadataRows") or []
    parts = []
    for r in rows:
        for part in r.get("metadataParts") or []:
            t = part.get("text") or ((part.get("avatarStack") or {}).get("avatarStackViewModel") or {}).get("text") or {}
            if t.get("content"):
                parts.append(t["content"])
        if parts:
            break  # the first row is "channel · views · age"
    channel = parts[0] if parts else ""
    views = parts[1] if len(parts) > 1 else ""
    if views and not live and "view" not in views.lower() and "watching" not in views.lower():
        views += " views"
    return {"id": vid, "title": (meta.get("title") or {}).get("content", ""), "channel": channel, "views": views,
            "age": parts[2] if len(parts) > 2 else "", "live": live, "length": badge,
            "thumb": thumbs[-1]["url"] if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            "url": f"https://www.youtube.com/watch?v={vid}"}


def youtube_search(q):
    """First page of YouTube results: {"videos": [...], "more": (client version, token) or None}."""
    for attempt in range(2):  # now and then YouTube sends a page without the data; a second try gets it
        body = http_get("https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": q, "hl": "en"}),
                        ua=UA_BROWSER, timeout=10).decode("utf-8", "replace")
        # YouTube tries out different page layouts: the data comes as a script variable or a JSON element.
        m = re.search(r"ytInitialData\"?\]?\s*=\s*\{", body) or re.search(r'id="yt-initial-data"[^>]*>\s*\{', body)
        if m:
            break
    else:
        raise ValueError("YouTube sent a page without results")
    data, _end = json.JSONDecoder().raw_decode(body, m.end() - 1)
    videos, token = _yt_page(data)
    ver = re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', body)
    return {"videos": videos, "more": (ver.group(1), token) if ver and token else None}


def youtube_more(more):
    """The next page of results, the way YouTube's own page fetches it when you scroll."""
    ver, token = more
    payload = json.dumps({"context": {"client": {"clientName": "WEB", "clientVersion": ver, "hl": "en"}},
                          "continuation": token}).encode()
    req = urllib.request.Request("https://www.youtube.com/youtubei/v1/search?prettyPrint=false", data=payload,
                                 headers={"User-Agent": UA_BROWSER, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        videos, token = _yt_page(json.loads(r.read()))
    return {"videos": videos, "more": (ver, token) if token else None}


_claude_ok = None  # learned once per run: is the claude CLI installed and signed in?
_running = set()   # overview processes, stopped when the bar closes

OVERVIEW_PROMPT = ("You write the short overview paragraph shown above web search results. Using the search "
                   "results given, answer the query directly in 2-4 plain sentences (at most 80 words), like an "
                   "encyclopedia. Never mention 'sources', 'results' or the search itself. No preamble, markdown, "
                   "lists, links or citations. If the results don't answer it, give the most useful short answer.")


def claude_overview(q, results, on_text, should_stop):
    """Stream a summary from Claude Haiku. Returns True if it produced text."""
    global _claude_ok
    if _claude_ok is False or not shutil.which("claude"):
        _claude_ok = False
        return False
    context = "\n".join(f"[{i + 1}] {t} ({domain(u)}): {s}" for i, (t, u, s) in enumerate(results[:6]))
    cmd = ["claude", "-p", "--model", "haiku", "--tools", "", "--no-session-persistence", "--strict-mcp-config",
           "--setting-sources", "", "--output-format", "stream-json", "--include-partial-messages", "--verbose",
           "--system-prompt", OVERVIEW_PROMPT, f"Query: {q}\n\nSearch results:\n{context}"]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=GLib.get_tmp_dir(),
                                start_new_session=True)
    except OSError:
        _claude_ok = False
        return False
    _running.add(proc)
    got = False
    deadline = time.time() + 30
    try:
        for line in proc.stdout:
            if should_stop() or time.time() > deadline:
                break
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "stream_event":
                d = (ev.get("event") or {}).get("delta") or {}
                if d.get("type") == "text_delta" and d.get("text"):
                    got = True
                    on_text(d["text"])
            elif ev.get("type") == "result" and ev.get("is_error"):
                break
    finally:
        stop_process(proc)
        _running.discard(proc)
    if not got and _claude_ok is None:
        _claude_ok = False  # e.g. not signed in: use plain results for the rest of this run
    elif got:
        _claude_ok = True
    return got


def stop_process(proc):
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass


# --------------------------------------------------------------------------
# Talking to Hyprland (the bar's shape is the window's own shape)
# --------------------------------------------------------------------------

def hypr(lua):
    try:
        return subprocess.run(["hyprctl", "repl", lua], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def hypr_clients():
    try:
        return json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=2).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


_can_play = None


def can_play_here():
    """The video player needs yt-dlp and python-mpv (see player.py); without them, Enter opens YouTube."""
    global _can_play
    if _can_play is None:
        import importlib.util  # noqa: PLC0415
        _can_play = bool(shutil.which("yt-dlp")) and importlib.util.find_spec("mpv") is not None
    return _can_play


def my_window():
    """(address, (x, y)) of this bar in Hyprland, or (None, None)."""
    try:
        clients = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=2).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None, None
    for c in clients:
        if c.get("pid") == os.getpid() and c.get("class") == APP_CLASS:
            return c["address"], tuple(c["at"])
    return None, None


# --------------------------------------------------------------------------
# Widgets
# --------------------------------------------------------------------------

CSS = """
/* Frosted glass: GTK 4.24 hands backdrop-filter to Hyprland as the area to blur (ext-background-effect). */
window.hypr-search { background-color: alpha(@window_bg_color, 0.80); backdrop-filter: blur(24px); }
.pill { min-height: 56px; padding: 0 14px 0 14px; }
.query { font-size: 1.32em; caret-color: @accent_color; }
.engine-chip { background: alpha(@accent_bg_color, 0.16); color: @accent_color; border-radius: 999px;
               padding: 3px 11px 3px 4px; font-weight: 700; }
.badge { border-radius: 999px; font-weight: 800; font-size: 0.82em; }
.badge.serif { font-family: serif; font-size: 1.05em; font-weight: 600; }
.go-hint { opacity: 0.80; font-size: 0.9em; }
.badge.web-results { background: #bb431f; color: #ffffff; }
.divider { background: alpha(@window_fg_color, 0.09); min-height: 1px; margin: 0 18px; }
.answer { padding: 14px 22px 6px 22px; }
.answer-head { color: @accent_color; font-weight: 700; font-size: 0.86em; }
.answer-title { font-weight: 750; font-size: 1.25em; }
.paragraph { font-size: 1.06em; line-height: 1.42; }
.source { border-radius: 999px; padding: 2px 10px; min-height: 0; font-size: 0.84em; font-weight: 600;
          background: alpha(@window_fg_color, 0.07); }
.source:hover { background: alpha(@accent_bg_color, 0.22); }
.skeleton { border-radius: 6px; min-height: 12px; animation: shimmer 0.9s ease-in-out infinite alternate; }
@keyframes shimmer { from { background-color: alpha(@window_fg_color, 0.05); }
                     to   { background-color: alpha(@window_fg_color, 0.17); } }
.thumb { border-radius: 14px; }
.footer { font-size: 0.84em; opacity: 0.5; }
.pick { border-radius: 12px; padding: 7px 12px; }
.pick:hover { background: alpha(@window_fg_color, 0.05); }
.pick.picked { background: alpha(@accent_bg_color, 0.15); box-shadow: inset 3px 0 @accent_color; }
.pick-title { font-weight: 700; }
.pick.picked .pick-title { color: @accent_color; }
.pick-desc { opacity: 0.72; font-size: 0.95em; }
.pick-section { font-size: 0.78em; font-weight: 800; opacity: 0.5; margin: 6px 0 0 12px; }
.para-section { color: @accent_color; font-weight: 700; font-size: 0.86em; }
.footer.history-keys { opacity: 0.75; margin-top: 8px; }
.footer .keys { font-weight: 700; }
.prefix-word { font-family: monospace; font-weight: 700; color: @accent_color; }
.problem { color: @warning_color; font-size: 0.85em; }
.video-title { font-weight: 750; font-size: 1.1em; }
.video-meta { opacity: 0.68; font-size: 0.93em; }
.help-row { padding: 4px 12px; }
""" + search_reminders.CSS


class GoogleMark(Gtk.DrawingArea):
    """A small four-color G, drawn rather than shipped as an image."""

    def __init__(self, size=26):
        super().__init__(content_width=size, content_height=size, valign=Gtk.Align.CENTER)
        self.set_draw_func(self.draw)

    @staticmethod
    def draw(_area, cr, w, h):
        import math
        cx, cy = w / 2, h / 2
        r = min(w, h) / 2 - 3.2
        lw = r * 0.42
        cr.set_line_width(lw)
        arcs = [((0.26, 0.53, 0.96), -20, 50), ((0.20, 0.66, 0.33), 50, 140),
                ((0.98, 0.74, 0.02), 140, 210), ((0.92, 0.26, 0.21), 210, 320)]
        for (rr, gg, bb), a0, a1 in arcs:
            cr.set_source_rgb(rr, gg, bb)
            cr.arc(cx, cy, r, math.radians(a0), math.radians(a1))
            cr.stroke()
        cr.set_source_rgb(0.26, 0.53, 0.96)
        cr.rectangle(cx - 0.5, cy - lw / 2, r + lw / 2, lw)
        cr.fill()


def badge_widget(engine: Engine, size=26):
    if engine.answer == "overview":
        label = Gtk.Label(label="D", width_request=size, height_request=size,
                          valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        label.add_css_class("badge")
        label.add_css_class("web-results")
        label.set_tooltip_text(engine.inline_name)
        return label
    if engine.badge == "google":
        return GoogleMark(size)
    lbl = Gtk.Label(label=engine.badge, width_request=size, height_request=size, valign=Gtk.Align.CENTER,
                    halign=Gtk.Align.CENTER)
    lbl.add_css_class("badge")
    if engine.badge == "W":
        lbl.add_css_class("serif")
    cls = "badge-" + re.sub(r"[^a-z0-9]", "", engine.key.lower())
    lbl.add_css_class(cls)
    if cls not in _badge_css:
        rgba = Gdk.RGBA()
        rgba.parse(engine.color)
        light = (0.299 * rgba.red + 0.587 * rgba.green + 0.114 * rgba.blue) > 0.6
        prov = Gtk.CssProvider()
        prov.load_from_string(f".{cls} {{ background-color: {engine.color}; color: {'#111' if light else '#fff'}; }}")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        _badge_css.add(cls)
    return lbl


_badge_css = set()


class Thumb(Gtk.Widget):
    """A fixed-size picture, cropped to fill and clipped to rounded corners."""

    def __init__(self, texture, size=96, radius=14):
        super().__init__(valign=Gtk.Align.START, halign=Gtk.Align.END)
        self.texture, self.size, self.radius = texture, size, radius

    def do_measure(self, _orientation, _for_size):
        return self.size, self.size, -1, -1

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        tw, th = self.texture.get_width(), self.texture.get_height()
        k = max(w / tw, h / th)
        dw, dh = tw * k, th * k
        clip = Gsk.RoundedRect()
        clip.init_from_rect(Graphene.Rect().init(0, 0, w, h), self.radius)
        snap.push_rounded_clip(clip)
        snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR,
                                   Graphene.Rect().init((w - dw) / 2, (h - dh) / 2, dw, dh))
        snap.pop()


class Reel(Gtk.Widget):
    """Video thumbnails in a row: the chosen one big in the middle, its neighbors peeking in at the
    edges, sliding along on a spring as you flip through. Draws itself, so 20+ pictures stay cheap."""

    CARD_W, CARD_H = 464, 261            # 16:9
    SHRINK, DIM = 0.13, 0.58             # how much smaller / fainter the neighbors are
    GAP = 14

    def __init__(self, on_pick, on_open):
        super().__init__(hexpand=True, halign=Gtk.Align.FILL)
        self.on_pick, self.on_open = on_pick, on_open
        self.textures, self.badges, self.live = [], [], []
        self.pos, self.anim, self.target = 0.0, None, 0
        self.set_cursor_from_name("pointer")
        click = Gtk.GestureClick()
        click.connect("released", self._clicked)
        self.add_controller(click)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES |
                                          Gtk.EventControllerScrollFlags.DISCRETE)
        wheel.connect("scroll", lambda _c, dx, dy: (self.on_pick(self.target + (1 if (dx or dy) > 0 else -1)), True)[1])
        self.add_controller(wheel)

    @property
    def step(self):
        return self.CARD_W * (1 - self.SHRINK / 2) + self.GAP

    def do_measure(self, orientation, _for_size):
        size = self.CARD_W if orientation == Gtk.Orientation.HORIZONTAL else self.CARD_H
        return size, size, -1, -1

    def add(self, videos):
        for v in videos:
            self.textures.append(None)
            self.badges.append(v["length"])
            self.live.append(v["live"])
        self.queue_draw()

    def set_texture(self, i, texture):
        self.textures[i] = texture
        if abs(i - self.pos) < 2.5:
            self.queue_draw()

    def go_to(self, i):
        self.target = i
        if self.anim:
            self.anim.pause()
        self.anim = Adw.SpringAnimation.new(self, self.pos, i, Adw.SpringParams.new(0.86, 1.0, 380.0),
                                            Adw.CallbackAnimationTarget.new(self._moved))
        self.anim.set_epsilon(0.002)
        self.anim.play()

    def _moved(self, value):
        self.pos = value
        self.queue_draw()

    def _clicked(self, _gesture, _n, x, _y):
        off = x - self.get_width() / 2
        if abs(off) <= self.CARD_W / 2:
            self.on_open(self.target)
        else:
            self.on_pick(self.target + (1 if off > 0 else -1))

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        n = len(self.textures)
        here = int(round(self.pos))
        near = range(here - 2, here + 3) if n else range(-1, 2)   # nothing yet: three empty cards
        for i in sorted(near, key=lambda k: -abs(k - self.pos)):  # farthest first, so the middle one is on top
            if n and not 0 <= i < n:
                continue
            d = i - self.pos
            a = min(abs(d), 1.0)
            k = 1 - self.SHRINK * a
            cw, ch = self.CARD_W * k, self.CARD_H * k
            x = w / 2 + d * self.step - cw / 2
            if x > w + 80 or x + cw < -80:
                continue
            snap.save()
            snap.translate(Graphene.Point().init(x, (h - ch) / 2))
            snap.scale(k, k)
            snap.push_opacity(1 - self.DIM * a)
            self._card(snap, i if n else None)
            snap.pop()
            snap.restore()

    def _card(self, snap, i):
        W, H = self.CARD_W, self.CARD_H
        clip = Gsk.RoundedRect()
        clip.init_from_rect(Graphene.Rect().init(0, 0, W, H), 16)
        snap.push_rounded_clip(clip)
        tex = self.textures[i] if i is not None else None
        if tex:
            tw, th = tex.get_width(), tex.get_height()
            s = max(W / tw, H / th)
            snap.append_scaled_texture(tex, Gsk.ScalingFilter.TRILINEAR,
                                       Graphene.Rect().init((W - tw * s) / 2, (H - th * s) / 2, tw * s, th * s))
        else:
            fg = self.get_color()
            fg.alpha = 0.08
            snap.append_color(fg, Graphene.Rect().init(0, 0, W, H))
        snap.pop()
        badge = self.badges[i] if i is not None else ""
        if badge:
            layout = self.create_pango_layout(badge)
            layout.set_font_description(Pango.FontDescription.from_string("Sans Bold 9.5"))
            _ink, logical = layout.get_pixel_extents()
            bw, bh = logical.width + 12, logical.height + 4
            bx, by = W - bw - 10, H - bh - 10
            pill = Gsk.RoundedRect()
            pill.init_from_rect(Graphene.Rect().init(bx, by, bw, bh), 6)
            snap.push_rounded_clip(pill)
            bg = Gdk.RGBA()
            bg.parse("rgba(204,0,0,0.92)" if self.live[i] else "rgba(0,0,0,0.78)")
            snap.append_color(bg, Graphene.Rect().init(bx, by, bw, bh))
            snap.pop()
            snap.save()
            snap.translate(Graphene.Point().init(bx + 6, by + 2))
            white = Gdk.RGBA()
            white.parse("white")
            snap.append_layout(layout, white)
            snap.restore()


def clear(box):
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


# --------------------------------------------------------------------------
# The bar
# --------------------------------------------------------------------------

class SearchBar(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Search")
        self.add_css_class(APP_CLASS)
        self.set_default_size(WIDTH, PILL_H)
        self.set_size_request(WIDTH, PILL_H)  # libadwaita's default minimum (360×200) would stop the pill
        self.top_left = None
        self.engines, self.default, self.overview_mode, problem = load_config()
        self.engine = self.default        # the engine the query goes to
        self.chip_engine = None           # set when a prefix was typed (shown as a chip)
        self.asked = None                 # the last query this chip looked up
        self.address = None
        self.shape = "pill"
        self.height = PILL_H
        self.generation = 0               # bumps on every search, so late answers from old ones are ignored
        self.shown_for = None             # (engine key, query) whose answer is on screen
        self.answer_url = None
        self._fit_pending = False
        self.view = None                  # "article" (paragraphs to step through) or "list" (choices)
        self.back = []                    # lists we came from, so ↑ on a first paragraph goes back
        self.paras, self.para_i, self.want_step = [], 0, 0
        self.footer = None
        self.max_h = MAX_H                # the video view is allowed to be taller
        self.videos, self.vsel, self.more, self.loading_more = [], 0, None, False
        self._thumb_lock = threading.Lock()
        self.sel, self.list_rows, self.help_engines = 0, [], []
        self.prepared, self.preparing, self.prep_procs = {}, set(), set()  # videos made ready to play
        self._dwell_id = 0

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(root)

        # --- the pill ---------------------------------------------------------
        pill = Gtk.Box(spacing=10)
        pill.add_css_class("pill")
        self.badge_slot = Gtk.Box(valign=Gtk.Align.CENTER)
        pill.append(self.badge_slot)
        self.chip = Gtk.Box(spacing=7, valign=Gtk.Align.CENTER)
        self.chip.add_css_class("engine-chip")
        self.chip.set_visible(False)
        pill.append(self.chip)
        self.entry = Gtk.Text(hexpand=True, valign=Gtk.Align.CENTER)
        self.entry.add_css_class("query")
        self.entry.connect("changed", self.on_changed)
        self.entry.connect("activate", self.on_enter)
        pill.append(self.entry)
        self.spinner = Adw.Spinner(valign=Gtk.Align.CENTER, width_request=20, height_request=20)
        self.spinner.set_visible(False)
        pill.append(self.spinner)
        self.go = Gtk.Label(label="↵", valign=Gtk.Align.CENTER)
        self.go.add_css_class("go-hint")
        self.go.set_max_width_chars(26)
        self.go.set_ellipsize(Pango.EllipsizeMode.END)
        pill.append(self.go)
        root.append(pill)

        # --- the card it grows into ------------------------------------------
        self.divider = Gtk.Box()
        self.divider.add_css_class("divider")
        self.divider.set_visible(False)
        root.append(self.divider)
        self.scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.scroller.set_visible(False)
        self.answer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.answer.add_css_class("answer")
        self.scroller.set_child(self.answer)
        root.append(self.scroller)
        self.foot_box = Gtk.Box(margin_start=22, margin_end=22, margin_top=4, margin_bottom=12)  # key hints, always in view
        self.foot_box.set_visible(False)
        root.append(self.foot_box)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        self.connect("close-request", self.on_close)

        self.problem = problem
        self.reminders = search_reminders.Reminders(self)
        self.update_engine()
        self.connect("map", lambda *_: GLib.timeout_add(60, self.find_address))
        test = os.environ.get("HYPR_SEARCH_TEST")  # test hook: type this and press Enter
        if test:
            GLib.timeout_add(int(os.environ.get("HYPR_SEARCH_TEST_DELAY", "700")), self._test, test)

    def _test(self, text):
        self.entry.set_text(text)
        self.entry.set_position(-1)
        if os.environ.get("HYPR_SEARCH_TEST_ENTER", "1") == "1":
            GLib.timeout_add(500, lambda: self.on_enter() and False)
        return False

    # ---- window shape ------------------------------------------------------
    def find_address(self, tries=[0]):
        self.address, self.top_left = my_window()
        tries[0] += 1
        if not self.address and tries[0] < 30:
            return True
        if self.height != PILL_H or self.shape != "pill":
            self.apply_shape(force=True)
        return False

    def apply_shape(self, force=False):
        if not self.address:
            return
        w = f'window = "address:{self.address}"'
        rnd, pwr = (ROUND_PILL, POWER_PILL) if self.shape == "pill" else (ROUND_CARD, POWER_CARD)
        hypr(f'hl.dispatch(hl.dsp.window.set_prop({{ prop = "rounding", value = "{rnd}", {w} }})) '
             f'hl.dispatch(hl.dsp.window.set_prop({{ prop = "rounding_power", value = "{pwr}", {w} }})) '
             f'hl.dispatch(hl.dsp.window.resize({{ x = {WIDTH}, y = {self.height}, {w} }})) '
             # Hyprland resizes around the center; pin the top edge so the pill grows downward.
             + (f'hl.dispatch(hl.dsp.window.move({{ x = {self.top_left[0]}, y = {self.top_left[1]}, {w} }}))'
                if self.top_left else ""))

    def set_height(self, h, shape):
        h = max(PILL_H, min(self.max_h, int(h)))
        if h == self.height and shape == self.shape:
            return
        self.height, self.shape = h, shape
        self.apply_shape()

    def collapse(self):
        self.generation += 1
        self.shown_for = None
        self.view, self.back, self.footer = None, [], None
        self.answer_url = None
        self.max_h = MAX_H
        self.spinner.set_visible(False)
        self.go.set_visible(True)
        self.divider.set_visible(False)
        self.scroller.set_visible(False)
        self.foot_box.set_visible(False)
        clear(self.answer)
        self.set_height(PILL_H, "pill")

    def expand(self, height_hint):
        self.divider.set_visible(True)
        self.scroller.set_visible(True)
        self.set_height(height_hint, "card")

    def fit(self):
        """Grow (or shrink) the card to fit its content."""
        self._fit_pending = False
        if not self.scroller.get_visible():
            return False
        _min, nat, _b1, _b2 = self.answer.measure(Gtk.Orientation.VERTICAL, WIDTH)
        if self.foot_box.get_visible():
            nat += self.foot_box.measure(Gtk.Orientation.VERTICAL, WIDTH)[1]
        self.set_height(PILL_H + 1 + nat, "card")
        return False

    def fit_soon(self, delay=120):
        if not self._fit_pending:
            self._fit_pending = True
            GLib.timeout_add(delay, self.fit)

    # ---- typing ------------------------------------------------------------
    def update_engine(self):
        if (self.engine is HISTORY) != (self.chip_engine is HISTORY):
            # Undo must never restore a private topic into a web engine.
            self.entry.set_enable_undo(self.chip_engine is not HISTORY)
            self.entry.set_input_hints(Gtk.InputHints.PRIVATE if self.chip_engine is HISTORY else Gtk.InputHints.NONE)
        self.engine = self.chip_engine or self.default
        self.asked = None
        clear(self.badge_slot)
        self.badge_slot.append(badge_widget(self.default))
        self.badge_slot.set_visible(self.chip_engine is None)  # a chip brings its own badge
        clear(self.chip)
        if self.chip_engine:
            self.chip.append(badge_widget(self.chip_engine, 22))
            self.chip.append(Gtk.Label(label=self.chip_engine.inline_name))
        self.chip.set_visible(self.chip_engine is not None)
        if self.chip_engine:
            hint = "Type a question" if self.engine.answer == "overview" else f"Search {self.chip_engine.inline_name}"
        else:
            others = [e for e in self.engines.values() if e is not self.default and e.prefixes]
            wiki = next((e for e in others if e.answer == "wiki"), None)
            hint = f"Search {self.default.inline_name}"
            if wiki and self.default.answer != "overview":
                hint += f"   ·   {wiki.prefixes[0]} … for {wiki.name}"
            hint += "   ·   ? for more"
        if self.engine is HISTORY:
            hint = "Topic or Enter for all releases"
        self.entry.set_placeholder_text(hint)
        self.entry.set_tooltip_text(self.overview_disclosure() if self.engine.answer == "overview" else None)
        self.update_key_hint()

    def overview_disclosure(self):
        detail = "If DuckDuckGo has no results, BrOS also asks Wikipedia."
        if self.overview_mode in ("auto", "claude") and _claude_ok is not False and shutil.which("claude"):
            detail += " Claude may receive your query and results to write a summary."
        return detail

    def update_key_hint(self):
        plan = self.reminders.plan
        if self.engine is HISTORY:
            hint = "Offline"
        elif self.entry.get_text().startswith("?"):
            hint = "↵ Choose"
        elif plan:
            hint = self.reminders.hint()
        elif self.engine.answer == "overview":
            hint = f"Ctrl+Enter opens {self.engine.name}"
        else:
            hint = "↵"
        self.go.set_label(hint)
        self.go.set_tooltip_text(hint)
        self.go.set_css_classes(["go-hint", "understood"] if plan else ["go-hint"])

    def show_bell(self, on):
        """A bell where the search engine's letter is, while the words are a reminder."""
        if on == isinstance(self.badge_slot.get_first_child(), Gtk.Image):
            return
        clear(self.badge_slot)
        if not on:
            self.badge_slot.append(badge_widget(self.default))
            return
        bell = Gtk.Image(icon_name="alarm-symbolic", pixel_size=15, width_request=26, height_request=26)
        bell.add_css_class("bell")
        self.badge_slot.append(bell)

    def prefix_engine(self, word):
        word = word.lower()
        for e in self.engines.values():
            if word in e.prefixes:
                return e
        return None

    def on_changed(self, *_):
        text = self.entry.get_text()
        # A custom bros: keeps its normal behavior. Otherwise claim even a
        # pasted or spaceless prefix before reminders or a previous chip see it.
        prefix = re.match(r"(?i)^\s*(?:bros\s*[:：]\s*)+", text)
        if self.engine is HISTORY or (prefix and not self.prefix_engine("bros:")):
            self.reminders.plan = None
            self.show_bell(False)
            if self.shown_for:
                self.collapse()
            if self.engine is not HISTORY:
                self.chip_engine = HISTORY
                self.update_engine()
            if prefix:
                self.entry.set_text(text[prefix.end():])
                self.entry.set_position(-1)
            return
        self.show_bell(self.reminders.typed(text.strip()) is not None)
        self.update_key_hint()
        m = re.match(r"^(\S+)\s", text)
        # After a lookup, a prefix starts the next one. The word the last query began with is still a word.
        if m and (not self.chip_engine or (self.asked and m.group(1).lower() != self.asked.split()[0].lower())):
            e = self.prefix_engine(m.group(1))
            if e:
                self.chip_engine = e
                self.update_engine()
                self.entry.set_text(text[m.end():])
                self.entry.set_position(-1)
                return
        if text.startswith("?"):
            self.show_help(text[1:].strip())  # straight away, and narrowed down by whatever follows the ?
            return
        if self.shown_for and (self.engine.key, text.strip()) != self.shown_for:
            self.collapse()

    def on_key(self, _ctrl, keyval, _code, state):
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval == Gdk.KEY_BackSpace and self.chip_engine and not self.entry.get_text() \
                and not self.entry.get_selection_bounds():
            if self.chip_engine is HISTORY:
                self.collapse()
            word = "" if self.chip_engine is HISTORY else self.chip_engine.prefixes[0]
            self.chip_engine = None
            self.update_engine()
            self.entry.set_text(word)
            self.entry.set_position(-1)
            return True
        if keyval == Gdk.KEY_Tab and not self.chip_engine:
            e = self.prefix_engine(self.entry.get_text().strip())
            if e:
                self.chip_engine = e
                self.update_engine()
                self.entry.set_text("")
            return True
        if self.engine is HISTORY and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.on_enter()
            return True
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and self.view == "video" and self.shown_for and (ctrl or shift):
            if ctrl and self.videos:
                self.open_url(self.videos[self.vsel]["url"])      # this one, on YouTube
            else:
                self.open_url(self.engine.url(self.entry.get_text().strip()))  # the whole results page
            return True
        if self.view == "reminders" and (keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete) and self.reminders.remove()
                                         or ctrl and keyval in (Gdk.KEY_z, Gdk.KEY_Z) and self.reminders.undo):
            if ctrl:
                self.reminders.put_back()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and ctrl:
            if self.view == "help":
                return True
            if self.view == "list" and self.shown_for:
                self.open_url(article_url(self.list_engine.api, self.list_ans["items"][self.sel]["title"]))
                return True
            q = self.entry.get_text().strip()
            if q:
                self.open_url(self.engine.url(q))
            return True
        arrows = (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Page_Up, Gdk.KEY_Page_Down)
        if self.view == "video":
            arrows += (Gdk.KEY_Left, Gdk.KEY_Right)  # flipping through thumbnails is sideways
        if self.shown_for and self.view and keyval in arrows:
            step = -1 if keyval in (Gdk.KEY_Up, Gdk.KEY_Page_Up, Gdk.KEY_Left) else 1
            big = keyval in (Gdk.KEY_Page_Up, Gdk.KEY_Page_Down)
            if self.view == "release":
                adj = self.scroller.get_vadjustment()
                adj.set_value(adj.get_value() + step * (adj.get_page_size() * .9 if big else 48))
            elif self.view in ("list", "help", "reminders"):
                self.select(self.sel + step * (5 if big else 1))
            elif self.view == "video":
                self.pick_video(self.vsel + step * (5 if big else 1))
            else:
                self.step_para(step)
            return True
        return False

    # ---- searching -----------------------------------------------------------
    def on_enter(self, *_):
        if self.view == "launching":
            return
        q = self.entry.get_text().strip()
        if self.engine is HISTORY:
            if self.view == "release":
                self.back_to_list()
            elif self.view == "list":
                self.open_item(self.sel)
            else:
                self.show_history(q)
            return
        if not q:
            return
        if q.startswith("?"):
            if self.view == "help" and self.help_engines:
                GLib.idle_add(self.use_engine, self.help_engines[self.sel])  # after Enter's own handling is done
            return
        if self.shown_for == (self.engine.key, q):
            if self.view == "reminders":
                self.reminders.pick()
            elif self.view == "list":
                self.open_item(self.sel)  # read the highlighted choice right here
            elif self.view == "video":
                self.watch(self.vsel)
            else:
                self.open_url(self.answer_url or self.engine.url(q))
            return
        e = self.engine
        self.asked = q
        if self.reminders.plan:
            self.reminders.enter(q)
            return
        if e.answer not in ("overview", "wiki", "videos", "define", "etym"):
            self.open_url(e.url(q))
            return
        if e.answer == "videos":
            self.start_videos(e, q)
            return
        self.generation += 1
        gen = self.generation
        self.shown_for = (e.key, q)
        self.answer_url = e.url(q)
        self.view, self.back = None, []
        self.foot_box.set_visible(False)
        clear(self.answer)
        self.spinner.set_visible(True)
        self.go.set_visible(e.answer == "overview")
        self.show_loading(e)
        self.expand(PILL_H + 1 + (190 if e.answer == "overview" else 150))
        worker = {"overview": self.run_overview, "define": self.run_define,
                  "etym": self.run_define}.get(e.answer, self.run_wiki)
        threading.Thread(target=worker, args=(gen, e, q), daemon=True).start()

    def show_history(self, topic):
        self.collapse()
        self.shown_for = (HISTORY.key, topic)
        try:
            items = release_matches(topic)
            intro = ("Releases mentioning this topic" if topic else "All releases") + "  ·  Newest first"
            if not items:
                intro = "No matches. Try another topic." if topic else "No releases found on this PC."
        except (ImportError, OSError, ValueError):
            items, intro = [], "Couldn’t read release notes on this PC."
        self.show_list(self.generation, HISTORY, dict(items=items, intro=intro, url=None), 0)
        self.divider.set_visible(True)
        self.scroller.set_visible(True)
        self.fit()

    def alive(self, gen):
        return gen == self.generation

    def show_loading(self, e):
        head = Gtk.Label(xalign=0, label="Searching DuckDuckGo…" if e.answer == "overview"
                         else "Looking it up…" if e.answer in ("define", "etym") else f"Looking it up on {e.name}…")
        head.add_css_class("answer-head")
        self.answer.append(head)
        self.sources = Gtk.Box(spacing=6)
        self.answer.append(self.sources)
        self.skeleton = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9, margin_top=2)
        for frac in (1.0, 0.96, 0.99, 0.62):
            bar = Gtk.Box(halign=Gtk.Align.START, width_request=int((WIDTH - 44) * frac))
            bar.add_css_class("skeleton")
            self.skeleton.append(bar)
        self.answer.append(self.skeleton)
        self.loading_head = head
        if e.answer == "overview":
            disclosure = Gtk.Label(xalign=0, label=self.overview_disclosure(), wrap=True)
            disclosure.add_css_class("go-hint")
            self.answer.append(disclosure)

    def finish(self, gen, footer):
        if not self.alive(gen):
            return
        self.spinner.set_visible(False)
        self.go.set_visible(True)
        if getattr(self, "skeleton", None) is not None and self.skeleton.get_parent():
            self.answer.remove(self.skeleton)
        foot = Gtk.Label(label=footer, xalign=0, wrap=True, max_width_chars=10, hexpand=True)
        foot.add_css_class("footer")
        if self.engine is HISTORY:
            foot.add_css_class("history-keys")
        clear(self.foot_box)
        self.foot_box.append(foot)
        self.foot_box.set_visible(True)
        self.footer = foot
        self.fit_soon(10)

    def fail(self, gen, text, footer):
        if not self.alive(gen):
            return
        self.loading_head.set_label(text)
        self.finish(gen, footer)

    # Google-style overview: results first (source chips), then the paragraph streams in.
    def run_overview(self, gen, e, q):
        ai = self.overview_mode in ("auto", "claude") and _claude_ok is not False and shutil.which("claude")
        try:
            results = web_results(q)
            problem = None if results else "No web results."
        except Exception as exc:  # noqa: BLE001 (network errors come in many shapes)
            results, problem = [], f"Couldn't reach the web ({type(exc).__name__})."
        from_wiki = False
        if not results:
            # Web search busy or blocked: Wikipedia's API still answers most "what is" questions.
            try:
                results = wiki_results(q)
                from_wiki = bool(results)
            except Exception:  # noqa: BLE001
                pass
        if not results and not ai:
            GLib.idle_add(self.fail, gen, problem, f"↵ Search {e.name} in your browser   ·   Esc close")
            return
        GLib.idle_add(self.show_sources, gen, results)
        streamed = False
        if self.overview_mode in ("auto", "claude") and _claude_ok is not False and shutil.which("claude"):
            GLib.idle_add(self.start_paragraph, gen, "Overview")
            streamed = claude_overview(q, results, lambda t: GLib.idle_add(self.add_text, gen, t),
                                       lambda: not self.alive(gen))
        if not streamed and self.alive(gen):
            if not results:
                GLib.idle_add(self.fail, gen, problem or "No answer.", f"↵ Search {e.name} in your browser   ·   Esc close")
                return
            best = next((r for r in results if len(r[2]) > 60), results[0])
            text, where = best[2], domain(best[1])
            if from_wiki:  # a whole first paragraph reads better than a search snippet
                try:
                    ans = wiki_answer(WIKIPEDIA_API, best[0])
                    if ans and ans["text"]:
                        text, where = ans["text"], f"Wikipedia: {ans['title']}"
                except Exception:  # noqa: BLE001
                    pass
            GLib.idle_add(self.start_paragraph, gen, f"Top result  ·  {where}", True)
            GLib.idle_add(self.add_text, gen, text)
            self.answer_url = e.url(q)
        GLib.idle_add(self.finish, gen, f"↵ Open in {e.name}   ·   click a source to open it   ·   Esc close")

    def show_sources(self, gen, results):
        if not self.alive(gen):
            return False
        seen = []
        for _t, url, _s in results:
            d = domain(url)
            if d in seen:
                continue
            seen.append(d)
            b = Gtk.Button(label=d)
            b.add_css_class("flat")
            b.add_css_class("source")
            b.set_tooltip_text(url)
            b.connect("clicked", lambda _b, u=url: self.open_url(u))
            self.sources.append(b)
            if len(seen) == 3:
                break
        self.sources.set_visible(bool(seen))
        ai = self.overview_mode != "snippet" and _claude_ok is not False and shutil.which("claude")
        self.loading_head.set_label("Writing an overview…" if ai else "Top result")
        return False

    def start_paragraph(self, gen, heading, replace=False):
        if not self.alive(gen):
            return False
        self.loading_head.set_label(("✦  " if heading == "Overview" else "") + heading)
        if replace and getattr(self, "para", None) is not None and self.para.get_parent():
            self.answer.remove(self.para)
        self.para = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True,
                              max_width_chars=10)
        self.para.add_css_class("paragraph")
        self.para.set_visible(False)
        self.answer.insert_child_after(self.para, self.sources)
        return False

    def add_text(self, gen, text):
        if not self.alive(gen):
            return False
        if self.skeleton.get_parent():
            self.answer.remove(self.skeleton)
        self.para.set_visible(True)
        self.para.set_label(self.para.get_label() + text)
        self.fit_soon()
        return False

    @staticmethod
    def etymology_message(q, origins):
        if origins.get("unavailable"):
            message = f"“{q}” isn't in the offline etymology set yet, and the internet lookup isn't reachable."
        else:
            message = f"No etymology found for “{q}”."
        if origins["near"]:
            message += "  Close: " + ", ".join(origins["near"])
        return message

    def run_define(self, gen, e, q):
        footer = "↵ Look it up on Wiktionary   ·   Esc close"

        def show(title, pages, etym_urls, pending=False):
            (label, text), rest = pages[0], pages[1:]
            first = {"title": title, "text": text, "section": label, "url": e.url(title), "etym_urls": etym_urls}
            if e.answer == "define":
                first.update(text=f"{label}\n{text}", section=None)
            GLib.idle_add(self.show_wiki, gen, e, first, None)
            GLib.idle_add(self.set_paragraphs, gen, rest, pending)

        if e.answer == "etym":
            origins = etymology_answer(q, canceled=lambda: not self.alive(gen))
            if origins["pages"]:
                show(origins["title"], origins["pages"], origins["urls"])
            else:
                GLib.idle_add(self.fail, gen, self.etymology_message(q, origins), footer)
            return

        try:
            ans = define_answer(q)
        except (OSError, sqlite3.Error) as exc:
            GLib.idle_add(self.fail, gen, f"The offline dictionary isn't available ({type(exc).__name__}).", footer)
            return
        pages = ans["pages"]
        if not pages:
            hint = ("  Close: " + ", ".join(ans["near"])) if ans["near"] else ""
            pages = [("Definition", f"No definition found for “{q}”.{hint}")]
        show(ans["title"], pages, [None] * len(pages), pending=True)

        origins = etymology_answer(q, canceled=lambda: not self.alive(gen))
        GLib.idle_add(self.finish_definition_etymology, gen, q, origins)

    def finish_definition_etymology(self, gen, q, origins):
        if not self.alive(gen) or self.view != "article":
            return False
        pages, urls = origins["pages"], origins["urls"]
        if not pages:
            pages = [("Etymology", self.etymology_message(q, origins))]
            urls = [None]
        self.etym_urls.extend(urls)
        return self.set_paragraphs(gen, self.paras[1:] + pages)

    def run_wiki(self, gen, e, q):
        try:
            ans = wiki_answer(e.api, q)
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self.fail, gen, f"Couldn't reach {e.name} ({type(exc).__name__}).",
                          f"↵ Search {e.name} in your browser   ·   Esc close")
            return
        if ans and ans.get("kind") == "list":
            GLib.idle_add(self.show_list, gen, e, ans, 0)
            return
        if not ans or not ans["text"]:
            GLib.idle_add(self.fail, gen, f"No {e.name} article matched “{q}”.",
                          f"↵ Search {e.name} in your browser   ·   Esc close")
            return
        thumb = None
        if ans.get("thumb"):
            try:
                thumb = Gdk.Texture.new_from_bytes(GLib.Bytes.new(http_get(ans["thumb"])))
            except Exception:  # noqa: BLE001 (a missing picture is fine)
                thumb = None
        GLib.idle_add(self.show_wiki, gen, e, ans, thumb)
        try:  # the rest of the article, so ↓ can step through it without waiting
            paras = article_paragraphs(e.api, ans["title"])
        except Exception:  # noqa: BLE001
            paras = []
        GLib.idle_add(self.set_paragraphs, gen, paras)

    def show_wiki(self, gen, e, ans, thumb):
        if not self.alive(gen):
            return False
        self.answer_url = ans["url"] or self.answer_url
        self.answer.remove(self.loading_head)
        self.answer.remove(self.sources)
        row = Gtk.Box(spacing=16)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        title = Gtk.Label(label=ans["title"], xalign=0, wrap=True)
        title.add_css_class("answer-title")
        col.append(title)
        # Paragraphs slide past like a scroll: ↓ brings the next one up, ↑ the previous one.
        self.para_stack = Gtk.Stack(vhomogeneous=False, transition_duration=220)
        section = ans.get("section")
        self.article_url = self.answer_url
        self.etym_urls = ans.get("etym_urls")
        self.para_stack.add_child(self.para_widget(section, ans["text"]))
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL |
                                          Gtk.EventControllerScrollFlags.DISCRETE)
        wheel.connect("scroll", lambda _c, _dx, dy: (self.step_para(1 if dy > 0 else -1), True)[1])
        self.para_stack.add_controller(wheel)
        col.append(self.para_stack)
        row.append(col)
        if thumb:
            row.append(Thumb(thumb))
        self.answer.insert_child_after(row, None)
        self.loading_head = title
        self.view, self.article_engine = "article", e
        self.paras, self.para_i, self.want_step, self.paras_loaded = [(section, ans["text"])], 0, 0, False
        self.finish(gen, "")
        self.update_para_footer()
        return False

    @staticmethod
    def para_widget(section, text):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        if section:
            sec = Gtk.Label(label=section, xalign=0, wrap=True)
            sec.add_css_class("para-section")
            box.append(sec)
        if not text:
            return box
        para = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True,
                         max_width_chars=10, focusable=False)
        para.add_css_class("paragraph")
        box.append(para)
        return box

    def set_paragraphs(self, gen, paras, pending=False):
        if not self.alive(gen) or self.view != "article":
            return False
        shown = re.sub(r"\s+", " ", self.paras[0][1])
        rest = list(paras)
        while self.etym_urls is None and rest and re.sub(r"\s+", " ", rest[0][1])[:60] in shown:  # already part of the first paragraph
            rest.pop(0)
        self.paras = self.paras[:1] + rest
        self.paras_loaded = not pending
        self.update_para_footer()
        if self.want_step and (self.paras_loaded or len(self.paras) > self.para_i + 1):
            step, self.want_step = self.want_step, 0
            self.step_para(step)
        return False

    def step_para(self, delta):
        if self.view != "article":
            return
        j = self.para_i + delta
        if j < 0:
            if self.back:
                self.back_to_list()
            return
        if j >= len(self.paras):
            if not self.paras_loaded:
                self.want_step = delta  # still fetching the rest of the article: do it when it lands
            return
        old = self.para_stack.get_visible_child()
        new = self.para_widget(*self.paras[j])
        self.para_stack.add_child(new)
        self.para_stack.set_transition_type(Gtk.StackTransitionType.SLIDE_UP if delta > 0 else
                                            Gtk.StackTransitionType.SLIDE_DOWN)
        self.para_stack.set_visible_child(new)
        GLib.timeout_add(400, lambda: old.get_parent() and self.para_stack.remove(old) and False)
        self.para_i = j
        self.update_para_footer()
        self.fit_soon(10)

    def update_para_footer(self):
        if not self.footer or self.view != "article":
            return
        n, i = len(self.paras), self.para_i
        parts = []
        if i == 0 and self.back:
            parts.append("↑ back to the list")
        if n > 1 or not self.paras_loaded:
            parts.append(f"↑↓ paragraphs  {i + 1} / {n if self.paras_loaded else '…'}")
        site = "Wiktionary" if self.article_engine.answer == "define" else self.article_engine.name
        if self.etym_urls is not None:
            etym_url = self.etym_urls[i]
            self.answer_url = etym_url or self.article_url
            if etym_url:
                site = "Wikipedia" if urllib.parse.urlsplit(etym_url).netloc == "en.wikipedia.org" else "Wiktionary"
                parts.append(f"{site}, CC BY-SA")
        parts += [f"↵ Read on {site}", "Esc close"]
        self.footer.set_label("   ·   ".join(parts))

    # A disambiguation page ("EHR may refer to:"): every choice at once, ↑↓ to pick, ↵ to read it here.
    def show_list(self, gen, e, ans, sel):
        if not self.alive(gen):
            return False
        clear(self.answer)
        self.view, self.list_engine, self.list_ans = "list", e, ans
        self.answer_url = ans["url"] or self.answer_url
        head = Gtk.Label(label=ans["intro"], xalign=0, wrap=True)
        head.add_css_class("answer-head")
        self.answer.append(head)
        self.loading_head = head
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.list_rows, section = [], None
        for i, it in enumerate(ans["items"]):
            if it["section"] and it["section"] != section:
                section = it["section"]
                sl = Gtk.Label(label=section.upper(), xalign=0)
                sl.add_css_class("pick-section")
                box.append(sl)
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            row.add_css_class("pick")
            t = Gtk.Label(label=it["title"], xalign=0, wrap=True, max_width_chars=10)
            t.add_css_class("pick-title")
            row.append(t)
            if it["desc"]:
                d = Gtk.Label(label=it["desc"], xalign=0, wrap=True, max_width_chars=10, wrap_mode=Pango.WrapMode.WORD_CHAR)
                d.add_css_class("pick-desc")
                row.append(d)
            click = Gtk.GestureClick()
            click.connect("released", lambda *_a, i=i: self.open_item(i))
            row.add_controller(click)
            box.append(row)
            self.list_rows.append(row)
        self.answer.append(box)
        self.sel = 0
        if e is HISTORY:
            keys = "↑↓ releases   ·   ↵ read notes   ·   " if self.list_rows else ""
            self.finish(gen, keys + "Backspace on empty to leave   ·   Esc close")
        else:
            self.finish(gen, "↑↓ choose   ·   ↵ read it here   ·   Ctrl+↵ open in browser   ·   Esc close")
        self.select(sel)
        return False

    def select(self, i):
        if not self.list_rows:
            return
        i = max(0, min(len(self.list_rows) - 1, i))
        self.list_rows[self.sel].remove_css_class("picked")
        self.sel = i
        self.list_rows[i].add_css_class("picked")
        GLib.timeout_add(30, self.scroll_to_row, self.list_rows[i])

    def scroll_to_row(self, row):
        ok, b = row.compute_bounds(self.answer)
        if not ok:
            return False
        adj = self.scroller.get_vadjustment()
        top, page = adj.get_value(), adj.get_page_size()
        y, h = b.get_y(), b.get_height()
        if y < top + 8:
            target = max(0, y - 34)          # leave room for a section heading above
        elif y + h > top + page - 8:
            target = y + h - page + 30
        else:
            return False
        anim = Adw.TimedAnimation.new(self.scroller, top, min(target, adj.get_upper() - page), 160,
                                      Adw.CallbackAnimationTarget.new(adj.set_value))
        anim.play()
        return False

    def open_item(self, i):
        """Read one of the choices right here; ↑ on its first paragraph comes back to the list."""
        if self.view != "list" or not self.list_ans["items"]:
            return
        e, ans = self.list_engine, self.list_ans
        self.back.append((e, ans, i))
        self.generation += 1
        gen = self.generation
        clear(self.answer)
        self.foot_box.set_visible(False)
        if e is HISTORY:
            self.view = "release"
            item = ans["items"][i]
            # Wrap printed lines to the card width, preserving paragraphs and bullets.
            title, lines = item["title"], []
            for kind, _, words in item["rows"]:
                if kind == "title" and words == title:
                    continue
                if kind == "heading":
                    self.answer.append(self.para_widget(title, "\n".join(lines).strip()))
                    title, lines = words, []
                elif lines and lines[-1] and words and not words.startswith(("- ", "• ", "* ")):
                    lines[-1] += " " + words
                else:
                    lines.append(words)
            self.answer.append(self.para_widget(title, "\n".join(lines).strip() or "Notes unavailable"))
            self.scroller.get_vadjustment().set_value(0)
            self.finish(gen, "↑↓ scroll   ·   ↵ back to releases   ·   Esc close")
            return
        self.view = None
        self.spinner.set_visible(True)
        self.go.set_visible(False)
        self.show_loading(e)
        self.fit_soon(10)
        threading.Thread(target=self.run_wiki, args=(gen, e, ans["items"][i]["title"]), daemon=True).start()

    def back_to_list(self):
        e, ans, sel = self.back.pop()
        self.generation += 1
        self.show_list(self.generation, e, ans, sel)

    # ---- ? : every prefix, the moment ? is typed --------------------------------
    def show_help(self, filt=""):
        """The list of prefixes. Whatever follows the ? narrows it down; ↑↓ and Enter (or a click) pick one."""
        f = filt.lower()
        options = list(self.engines.values())
        if not self.prefix_engine("bros:"):
            options.insert(1, HISTORY)
        engines = [e for e in options
                   if not f or f in e.name.lower() or f in e.inline_name.lower() or any(x.startswith(f) for x in e.prefixes)]
        keep = None
        if self.view == "help" and self.help_engines and self.sel < len(self.help_engines):
            keep = self.help_engines[self.sel]
        first = self.view != "help"
        self.generation += 1
        self.max_h = MAX_H
        self.view, self.back, self.help_engines = "help", [], engines
        clear(self.answer)
        head = Gtk.Label(xalign=0, wrap=True, label="Start with a word and a space to search somewhere else" if engines
                         else f"No prefix matches “{filt}”")
        head.add_css_class("answer-head")
        self.answer.append(head)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.list_rows = []
        words = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for e in engines:
            row = Gtk.Box(spacing=14)
            row.add_css_class("pick")
            row.add_css_class("help-row")
            row.append(badge_widget(e, 22))
            word = Gtk.Label(label=(e.prefixes[0] + " …") if e.prefixes else "", xalign=0)
            word.add_css_class("prefix-word")
            words.add_widget(word)
            row.append(word)
            what = {"overview": f"results here · Ctrl+Enter opens {e.name}", "wiki": "the article right here, ↑↓ to keep reading",
                    "history": "offline notes · try bros: Halfpipe",
                    "videos": "thumbnails right here, ←→ to flip, ↵ to watch",
                    "define": "offline definitions and word origins, ↑↓ for more",
                    "etym": "word origins, offline first, ↑↓ for more",
                    "none": "opens in your browser"}.get(e.answer, "opens in your browser")
            name = Gtk.Label(xalign=0, use_markup=True, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                             label=f"<b>{GLib.markup_escape_text(e.inline_name)}</b>  ·  {GLib.markup_escape_text(what)}"
                                   + ("  (default)" if e is self.default else ""))
            row.append(name)
            click = Gtk.GestureClick()
            click.connect("released", lambda *_a, e=e: self.use_engine(e))
            row.add_controller(click)
            box.append(row)
            self.list_rows.append(row)
        self.answer.append(box)
        if self.problem:
            p = Gtk.Label(label=self.problem, xalign=0, wrap=True)
            p.add_css_class("problem")
            self.answer.append(p)
        note = Gtk.Label(xalign=0, wrap=True, label="Add your own in ~/.config/hypr/search.toml   ·   "
                                                    "Tab turns a typed prefix into a chip   ·   "
                                                    "“remind me at 6 to call Mom” works here too")
        note.add_css_class("footer")
        self.answer.append(note)
        self.shown_for = (self.engine.key, self.entry.get_text().strip())
        self.finish(self.generation, "↑↓ choose   ·   ↵ search with it   ·   Backspace close   ·   Esc close"
                    if engines else "Backspace to try again   ·   Esc close")
        self.sel = 0
        self.select(engines.index(keep) if keep in engines else 0)
        if first:
            self.divider.set_visible(True)
            self.scroller.set_visible(True)
            self.fit()
        self.fit_soon(20)

    def use_engine(self, e):
        """Picked from the ? list: it becomes the chip, ready for a query."""
        self.chip_engine = e
        self.update_engine()
        self.entry.set_text("")  # on_changed sees the chip and folds the list away
        self.entry.grab_focus()

    # ---- yt : thumbnails to flip through ---------------------------------------
    def room(self):
        """How tall the card may grow before it runs off the bottom of the screen."""
        if not self.top_left:
            return MAX_H
        try:
            mons = json.loads(subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, text=True,
                                             timeout=2).stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return MAX_H
        x, y = self.top_left
        for m in mons:
            w, h = m["width"] / m["scale"], m["height"] / m["scale"]
            if m.get("transform", 0) % 2:
                w, h = h, w
            if m["x"] <= x < m["x"] + w and m["y"] <= y < m["y"] + h:
                return max(MAX_H, min(620, int(m["y"] + h - y - max(m.get("reserved") or [0]) - 16)))
        return MAX_H

    def start_videos(self, e, q):
        self.generation += 1
        gen = self.generation
        self.shown_for = (e.key, q)
        self.answer_url = e.url(q)
        self.view, self.back, self.video_engine = None, [], e
        self.videos, self.vsel, self.more, self.loading_more = [], 0, None, False
        self.thumbs = {"workers": 0, "claimed": set(), "videos": self.videos}
        self.foot_box.set_visible(False)
        clear(self.answer)
        self.spinner.set_visible(True)
        self.go.set_visible(False)
        self.reel = Reel(self.pick_video, self.watch)
        self.answer.append(self.reel)
        # Title and channel under the picture. The hidden two-line page keeps the height steady,
        # so the card doesn't jump as titles get longer or shorter.
        self.video_info = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=140,
                                    vhomogeneous=True, interpolate_size=False)
        self.video_info.add_child(self.video_info_box({"title": "Ag\nAg", "channel": "Ag", "views": "", "age": ""})[0])
        box, self.loading_head = self.video_info_box({"title": f"Searching {e.name}…", "channel": "", "views": "",
                                                      "age": ""})
        self.video_info.add_child(box)
        self.video_info.set_visible_child(box)
        self.info_child = box
        self.answer.append(self.video_info)
        self.max_h = self.room()
        self.expand(PILL_H + 1 + 14 + Reel.CARD_H + 10 + 70 + 6 + 34)  # about right; fit() makes it exact
        self.fit_soon(40)
        threading.Thread(target=self.run_videos, args=(gen, e, q), daemon=True).start()

    @staticmethod
    def video_info_box(v):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin_top=2, valign=Gtk.Align.START)
        title = Gtk.Label(label=v["title"], xalign=0, yalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=2,
                          ellipsize=Pango.EllipsizeMode.END, max_width_chars=10)
        title.add_css_class("video-title")
        box.append(title)
        meta = Gtk.Label(label="  ·  ".join(x for x in (v["channel"], v["views"], v["age"]) if x), xalign=0,
                         ellipsize=Pango.EllipsizeMode.END, max_width_chars=10)
        meta.add_css_class("video-meta")
        box.append(meta)
        return box, title

    def run_videos(self, gen, e, q):
        try:
            page = youtube_search(q)
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self.video_fail, gen, f"Couldn't reach {e.name} ({type(exc).__name__}).")
            return
        if not page["videos"]:
            GLib.idle_add(self.video_fail, gen, f"No videos for “{q}”.")
            return
        GLib.idle_add(self.show_videos, gen, page)

    def video_fail(self, gen, text):
        if not self.alive(gen):
            return False
        if self.reel.get_parent():
            self.answer.remove(self.reel)
        self.fail(gen, text, f"↵ Search {self.video_engine.name} in your browser   ·   Esc close")
        return False

    def show_videos(self, gen, page):
        if not self.alive(gen):
            return False
        self.view = "video"
        self.add_videos(page)
        self.finish(gen, "")
        self.vsel = -1
        self.pick_video(0)
        return False

    def add_videos(self, page):
        seen = {v["id"] for v in self.videos}
        new = [v for v in page["videos"] if v["id"] not in seen]
        self.videos.extend(new)
        self.reel.add(new)
        self.more = page["more"] if len(self.videos) < 120 else None
        return len(new)

    def pick_video(self, i):
        if self.view != "video" or not self.videos:
            return
        i = max(0, min(len(self.videos) - 1, i))
        if i != self.vsel:
            old = self.info_child
            self.info_child, _t = self.video_info_box(self.videos[i])
            self.video_info.add_child(self.info_child)
            self.video_info.set_visible_child(self.info_child)
            GLib.timeout_add(300, lambda: old.get_parent() and self.video_info.remove(old) and False)
            self.vsel = i
            self.reel.go_to(i)
        self.update_video_footer()
        if i >= len(self.videos) - 5 and self.more and not self.loading_more:
            self.load_more(self.generation)
        self.fetch_thumbs(self.generation)
        if self._dwell_id:
            GLib.source_remove(self._dwell_id)
        self._dwell_id = GLib.timeout_add(700, self._dwelled_timer, self.generation, i)

    # Resting on a thumbnail gets that video ready (~4 s of work), so Enter starts it almost at once.
    def _dwelled_timer(self, gen, i):
        self._dwell_id = 0
        return self._dwelled(gen, i)

    def _dwelled(self, gen, i):
        if gen != self.generation or i != self.vsel or not can_play_here():
            return False
        v = self.videos[i]
        # One at a time: each one keeps a CPU core busy for a few seconds (YouTube's checks run in JavaScript).
        if v["id"] in self.prepared or self.preparing or v.get("live"):
            return False
        self.preparing.add(v["id"])

        def work():
            try:
                from player import resolve  # noqa: PLC0415 (only needed once you look at videos)
                self.prepared[v["id"]] = resolve(v["url"], procs=self.prep_procs)
            except Exception:  # noqa: BLE001 (the player tries again itself)
                pass
            finally:
                self.preparing.discard(v["id"])
                GLib.idle_add(self._dwelled, gen, self.vsel)  # moved on meanwhile? get that one ready next
        threading.Thread(target=work, daemon=True).start()
        return False

    def watch(self, i):
        """Play it in the video player, which opens right on top of this thumbnail and grows."""
        if self.view != "video" or not 0 <= i < len(self.videos):
            return
        v = self.videos[i]
        if not can_play_here():
            self.open_url(v["url"])  # no yt-dlp / python-mpv: the browser it is
            return
        run = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
        thumb = None
        tex = self.reel.textures[i] if i < len(self.reel.textures) else None
        if tex:
            thumb = str(run / f"hypr-player-{os.getpid()}.png")
            tex.save_to_png(thumb)
        handoff = run / f"hypr-player-{os.getpid()}.json"
        handoff.write_text(json.dumps({"videos": self.videos, "index": i, "thumb": thumb,
                                       "prepared": {k: x for k, x in self.prepared.items()}}))
        script = str(Path(__file__).with_name("player.py"))
        cmd = ["python", script, str(handoff)]
        testing = bool(os.environ.get("HYPR_SEARCH_TEST_NO_OPEN"))  # test runs keep their env and a log
        if shutil.which("uwsm") and not testing:
            cmd = ["uwsm", "app", "--"] + cmd
        before = {c.get("address") for c in hypr_clients() if c.get("class") == "hypr-player"}
        log = open(run / "hypr-player.log", "w") if testing else subprocess.DEVNULL  # noqa: SIM115
        try:
            subprocess.Popen(cmd, stdout=log, stderr=log, start_new_session=True)
        except OSError:
            self.open_url(v["url"])
            return
        self.spinner.set_visible(True)
        self.go.set_visible(False)
        self.view = "launching"  # keys pause while the player comes up

        def wait(tries=[0]):  # close once the player is on screen, so there's no gap between the two
            tries[0] += 1
            if any(c.get("class") == "hypr-player" and c.get("address") not in before for c in hypr_clients()) \
                    or tries[0] > 40:
                self.close()
                return False
            return True
        GLib.timeout_add(100, wait)

    def update_video_footer(self):
        if self.footer and self.view == "video":
            n = f"{len(self.videos)}{'+' if self.more else ''}"
            watch = "↵ Watch" if can_play_here() else "↵ Watch on YouTube"
            self.footer.set_label(f"←→ flip through  {self.vsel + 1} / {n}   ·   {watch}   ·   Ctrl+↵ on YouTube   ·   "
                                  f"Shift+↵ all results   ·   Esc")

    # Pictures load nearest-first around the one in view, a few at a time.
    def fetch_thumbs(self, gen):
        st = self.thumbs
        with self._thumb_lock:
            spawn = max(0, 3 - st["workers"])
            st["workers"] += spawn
        for _ in range(spawn):
            threading.Thread(target=self.thumb_worker, args=(gen, st), daemon=True).start()

    def thumb_worker(self, gen, st):
        try:
            while self.alive(gen):
                with self._thumb_lock:
                    here, vids = self.vsel, st["videos"]
                    todo = [k for k in range(len(vids)) if k not in st["claimed"] and abs(k - here) <= 8]
                    if not todo:
                        return
                    i = min(todo, key=lambda k: (abs(k - here), k))
                    st["claimed"].add(i)
                    url = vids[i]["thumb"]
                try:
                    tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(http_get(url, ua=UA_BROWSER)))
                except Exception:  # noqa: BLE001 (that card stays a blank tile)
                    continue
                GLib.idle_add(self.got_thumb, gen, i, tex)
        finally:
            with self._thumb_lock:
                st["workers"] -= 1

    def got_thumb(self, gen, i, tex):
        if self.alive(gen) and self.view == "video":
            self.reel.set_texture(i, tex)
        return False

    def load_more(self, gen, tries=3):
        more, self.loading_more = self.more, True

        def work():
            try:
                page = youtube_more(more)
            except Exception:  # noqa: BLE001
                page = None
            GLib.idle_add(self.more_loaded, gen, page, tries)
        threading.Thread(target=work, daemon=True).start()

    def more_loaded(self, gen, page, tries):
        if not self.alive(gen) or self.view != "video":
            return False
        self.loading_more = False
        if page is None:
            self.more = None  # that's all we can get
        elif not self.add_videos(page) and self.more and tries > 1:
            self.load_more(gen, tries - 1)  # a page of only Shorts and playlists: try the next one
        self.update_video_footer()
        self.fetch_thumbs(gen)
        return False

    # ---- leaving -----------------------------------------------------------
    def open_url(self, url):
        if os.environ.get("HYPR_SEARCH_TEST_NO_OPEN"):  # test hook: say what would open instead of opening it
            print("would open", url, file=sys.stderr, flush=True)
            self.close()
            return
        launcher = ["uwsm", "app", "--", "xdg-open", url] if shutil.which("uwsm") else ["xdg-open", url]
        try:
            subprocess.Popen(launcher, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            Gio.AppInfo.launch_default_for_uri(url, None)
        self.close()

    def on_close(self, *_):
        self.generation += 1  # stops any running overview
        for proc in list(self.prep_procs):
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
        return False


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.connect("activate", self.on_activate)

    def on_activate(self, _app):
        prov = Gtk.CssProvider()
        prov.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.win = SearchBar(self)
        self.win.present()


def main(toggle):
    if toggle.read(1):  # A second press during imports. Skip the window entirely.
        return
    GLib.set_prgname(APP_CLASS)
    GLib.set_application_name("Search")
    app = App()
    app.connect("shutdown", lambda *_: [stop_process(p) for p in list(_running)])

    def quit_cleanly(*_):
        app.quit()
        return GLib.SOURCE_REMOVE

    GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, toggle.fileno(), GLib.IO_IN, quit_cleanly)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, quit_cleanly)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, quit_cleanly)
    app.run([])


if __name__ == "__main__":
    with _toggle:
        main(_toggle)

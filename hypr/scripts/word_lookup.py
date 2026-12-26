"""Definitions and word origins for BrOS Search and the dictionary command."""
from contextlib import closing
import html
from html.parser import HTMLParser
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import textwrap
import time
import unicodedata
import urllib.parse
import urllib.request
import zlib

LOOKUPS = ["define", "origin"]
UA_API = "BrOS Search/1.0 (desktop word lookup)"
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"


def strip_tags(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
PERSONAL = Path.home() / ".local/share/offline-dictionary"
INSTALLED = DATA_HOME / "hyprbro/dictionary"


def data_file(name):
    personal = PERSONAL / name
    return personal if personal.is_file() else INSTALLED / name


DICTIONARY_DB = data_file("entries.sqlite")
POS_LABELS = {"noun": "noun", "verb": "verb", "adj": "adjective", "adv": "adverb"}
SENSES_PER_PAGE = 5


def define_answer(q):
    """Look a word up in the offline dictionary.
    Returns {"title", "pages": [(part of speech, text), ...]} or {"title", "pages": [], "near": [words]}."""
    word = " ".join(q.casefold().replace("_", " ").split())
    db = sqlite3.connect(DICTIONARY_DB.as_uri() + "?mode=ro", uri=True)
    try:
        pages, title = [], word
        for pos, label in POS_LABELS.items():
            forms = [word]
            forms.extend(r[0] for r in db.execute("select base from forms where word=? and pos=?", (word, pos)))
            if pos == "noun" and word.endswith("s"):
                forms.append(word[:-1])
                if word.endswith("ies"):
                    forms.append(word[:-3] + "y")
                if word.endswith(("ches", "shes", "xes", "sses", "zes")):
                    forms.append(word[:-2])
            for form in dict.fromkeys(forms):
                senses = [m for (m,) in db.execute(
                    "select meaning from entries where word=? and pos=? order by rank", (form, pos))]
                if not senses:
                    continue
                head = label if form == word else f"{label}  ·  {form}"
                for i in range(0, len(senses), SENSES_PER_PAGE):
                    chunk = senses[i:i + SENSES_PER_PAGE]
                    text = "\n".join(f"{i + n}. {m}" for n, m in enumerate(chunk, 1))
                    more = f"  ({i + 1}–{i + len(chunk)} of {len(senses)})" if len(senses) > SENSES_PER_PAGE else ""
                    pages.append((head + more, text))
                break
        near = []
        if not pages and word:
            near = [r[0] for r in db.execute(
                "select distinct word from entries where word like ? escape '\\' order by length(word), word limit 8",
                (word[:max(3, len(word) - 2)].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",))]
        return {"title": word, "pages": pages, "near": near}
    finally:
        db.close()


ETYMOLOGY_DB = data_file("etymology.sqlite")


def local_etymology_answer(requested, word, bases):
    """Return offline etymology pages and their Wiktionary links."""
    pages, urls, near = [], [], []
    title = requested
    with closing(sqlite3.connect(ETYMOLOGY_DB.as_uri() + "?mode=ro", uri=True)) as db:
        def entries(key, spelling):
            return db.execute(
                """SELECT word, number, pos, body FROM etymology WHERE key=?
                   ORDER BY word != ?, word != key, word, number, rowid""", (key, spelling)
            ).fetchall()

        matches = entries(word, unicodedata.normalize("NFC", requested))
        rows = [row for row in matches if row[0] in (requested, word)]
        if not rows:
            for base in bases:
                rows = entries(base, base)
                if rows:
                    break
        rows = rows or matches
        if rows:
            title = rows[0][0]
        for spelling, number, pos, body in rows:
            if spelling != title:
                break
            heading = f"Etymology {number}" if number else "Etymology"
            anchor = f"Etymology_{number}" if number else "Etymology"
            url = "https://en.wiktionary.org/wiki/" + urllib.parse.quote(spelling.replace(" ", "_"), safe="")
            labels = sorted(filter(None, pos.split("|")))
            if labels:
                heading += " · " + ", ".join(labels)
            for i, text in enumerate(etymology_chunks(body)):
                pages.append((heading if i == 0 else f"{heading} (continued)", text))
                urls.append(f"{url}#{anchor}")

        if not pages and word:
            for length in range(len(word), max(1, len(word) - 4), -1):
                prefix = word[:length]
                near = [spelling for (spelling,) in db.execute(
                    """SELECT DISTINCT word FROM etymology WHERE key >= ? AND key < ?
                       ORDER BY length(word), word LIMIT 8""", (prefix, prefix + "\U0010ffff")
                )]
                if near:
                    break
    return {"title": title, "pages": pages, "near": near, "urls": urls}


WIKTIONARY_API = "https://en.wiktionary.org/w/api.php"
ETYMOLOGY_CACHE = PERSONAL / "etymology-online.sqlite"
if not ETYMOLOGY_CACHE.is_file():
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    ETYMOLOGY_CACHE = cache / "hyprbro/dictionary/etymology-online.sqlite"
ETYMOLOGY_MISS_TTL = 24 * 60 * 60
ETYMOLOGY_POS = {
    "adjective", "adverb", "conjunction", "determiner", "interjection", "noun",
    "numeral", "particle", "phrase", "postposition", "prefix", "preposition",
    "pronoun", "proper noun", "proverb", "suffix", "symbol", "verb",
}


def etymology_candidates(q):
    requested = unicodedata.normalize("NFC", " ".join(q.replace("_", " ").split()))
    word = unicodedata.normalize("NFC", requested.casefold())
    bases = []
    if word and DICTIONARY_DB.is_file():
        try:
            with closing(sqlite3.connect(DICTIONARY_DB.as_uri() + "?mode=ro", uri=True)) as db:
                bases = [base for (base,) in db.execute(
                    "SELECT DISTINCT base FROM forms WHERE word=? ORDER BY base", (word,)
                )]
        except sqlite3.Error:
            pass
    # WordNet omits regular forms such as "boxes" from its exceptions table.
    if word.endswith("ies"):
        bases.append(word[:-3] + "y")
    if word.endswith(("ches", "shes", "xes", "sses", "zes")):
        bases.append(word[:-2])
    if word.endswith("s"):
        bases.append(word[:-1])
    return requested, word, list(dict.fromkeys(base for base in bases if base and base != word))


def cached_etymology(word, answer=None):
    try:
        if answer is None:
            if not ETYMOLOGY_CACHE.is_file():
                return None
            with closing(sqlite3.connect(ETYMOLOGY_CACHE.as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
                row = db.execute("SELECT fetched_at, answer FROM answers WHERE query=?", (word,)).fetchone()
            if row:
                data = json.loads(row[1])
                if data["pages"] or time.time() - row[0] < ETYMOLOGY_MISS_TTL:
                    data["pages"] = [tuple(page) for page in data["pages"]]
                    return data
            return None

        ETYMOLOGY_CACHE.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(ETYMOLOGY_CACHE, timeout=0.25)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS answers (
                query TEXT PRIMARY KEY, fetched_at INTEGER NOT NULL, answer TEXT NOT NULL
            )""")
            db.execute("INSERT OR REPLACE INTO answers VALUES (?, ?, ?)",
                       (word, int(time.time()), json.dumps(answer, ensure_ascii=False)))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        # The cache is optional, including when another bar has it open for writing.
        pass
    return None


class EtymologyProse(HTMLParser):
    """Keep the lead prose from the MediaWiki-rendered section."""

    BLOCKS = {"p", "li", "blockquote"}
    OMIT = {"style", "script", "sup", "table", "figure", "dl"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.stack = []
        self.template_error = False

    def handle_starttag(self, tag, attrs):
        classes = set((dict(attrs).get("class") or "").split())
        hidden = tag in self.OMIT or bool(classes & {"etytree", "NavFrame", "mw-editsection", "error"})
        self.template_error |= "error" in classes
        if tag in self.BLOCKS and not hidden:
            self.parts.append(" ")
        if tag not in self.VOID:
            self.stack.append((tag, hidden))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                if tag in self.BLOCKS:
                    self.parts.append(" ")
                return

    def handle_data(self, data):
        if not any(hidden for _, hidden in self.stack) and any(tag in self.BLOCKS for tag, _ in self.stack):
            self.parts.append(data)

    def body(self):
        return " ".join("".join(self.parts).split())


class EtymologyUnavailable(Exception):
    pass


def etymology_api(api, deadline, canceled, **params):
    remaining = deadline - time.monotonic()
    if canceled() or remaining <= 0:
        raise EtymologyUnavailable()
    data = urllib.parse.urlencode({"action": "parse", "format": "json", "formatversion": 2, **params})
    headers = {"User-Agent": UA_API, "Accept-Encoding": "gzip", "Accept": "application/json"}
    request = urllib.request.Request(api, data=data.encode(), headers=headers) if "text" in params else (
        urllib.request.Request(api + "?" + data, headers=headers)
    )
    try:
        with urllib.request.urlopen(request, timeout=min(3, remaining)) as response:
            compressed = response.headers.get("Content-Encoding", "").lower() == "gzip"
            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if compressed else None
            payload = bytearray()
            wire_size = 0
            while True:
                if canceled() or time.monotonic() > deadline:
                    raise EtymologyUnavailable()
                chunk = response.read1(4096)
                if not chunk:
                    break
                wire_size += len(chunk)
                if wire_size > 64 * 1024:
                    raise EtymologyUnavailable()
                if decoder:
                    chunk = decoder.decompress(chunk, 384 * 1024 - len(payload) + 1)
                payload.extend(chunk)
                if len(payload) > 384 * 1024:
                    raise EtymologyUnavailable()
        if decoder and not decoder.eof:
            raise EtymologyUnavailable()
        result = json.loads(payload)
    except (OSError, ValueError, zlib.error, http.client.HTTPException) as exc:
        raise EtymologyUnavailable() from exc
    if not isinstance(result, dict):
        raise EtymologyUnavailable()
    if result.get("error", {}).get("code") == "missingtitle":
        return {}
    if "parse" not in result:
        raise EtymologyUnavailable()
    return result["parse"]


def wiki_etymology(word, api, request):
    section_list = request(api, page=word, prop="sections", redirects=1)
    if not section_list:
        return [], [], word
    title = section_list["title"]
    sections = section_list["sections"]
    wiktionary = api == WIKTIONARY_API
    if wiktionary:
        english = next((i for i, section in enumerate(sections)
                        if section["level"] == "2" and section["anchor"] == "English"), None)
        if english is None:
            return [], [], title
        end = next((i for i in range(english + 1, len(sections)) if sections[i]["level"] == "2"), len(sections))
        sections = sections[english + 1:end]
    pages, urls = [], []
    for i, section in enumerate(sections):
        label = strip_tags(section["line"])
        if not re.fullmatch(r"Etymology(?: \d+)?", label, re.IGNORECASE):
            continue
        payload = request(api, page=title, prop="text", section=section["index"],
                          disableeditsection=1).get("text", "")
        level = int(section["level"])
        prose = EtymologyProse()
        prose.feed(re.split(rf"<h[{level + 1}-6]\b", payload, maxsplit=1)[0] if level < 6 else payload)
        if prose.template_error and wiktionary:
            raw = request(api, page=title, prop="wikitext", section=section["index"]).get("wikitext", "")
            lead = re.split(rf"(?m)^={{{level + 1}}}", raw, maxsplit=1)[0] if level < 6 else raw
            # Parse the lead with the language heading restored for Wiktionary's templates.
            rendered = request(api, title=title, text="==English==\n" + lead,
                               prop="text", disableeditsection=1).get("text", "")
            prose = EtymologyProse()
            prose.feed(rendered)
        if prose.template_error:
            raise EtymologyUnavailable()
        body = prose.body()
        if not body or "This etymology is missing or incomplete" in body:
            continue
        labels = set()
        for following in sections[i + 1:]:
            if int(following["level"]) <= level:
                break
            pos = strip_tags(following["line"]).lower()
            if pos in ETYMOLOGY_POS:
                labels.add(pos)
        if wiktionary and labels:
            label += " · " + ", ".join(sorted(labels))
        origin = urllib.parse.urlsplit(api).netloc
        slug = urllib.parse.quote(title.replace(" ", "_"), safe="")
        anchor = urllib.parse.quote(section["anchor"], safe="_")
        for j, chunk in enumerate(etymology_chunks(body)):
            pages.append((label if j == 0 else f"{label} (continued)", chunk))
            urls.append(f"https://{origin}/wiki/{slug}#{anchor}")
    return pages, urls, title


def etymology_answer(q, *, canceled=lambda: False):
    """Look up origins locally, then through the Wikimedia APIs on a cache miss."""
    requested, word, bases = etymology_candidates(q)
    result = {"title": requested, "pages": [], "near": [], "urls": []}
    if not requested:
        return result
    try:
        result = local_etymology_answer(requested, word, bases)
    except (OSError, sqlite3.Error):
        pass
    if result["pages"]:
        return result
    cached = cached_etymology(requested)
    if cached is None and requested != word:
        folded = cached_etymology(word)
        if folded and folded["pages"]:
            cached = folded
    if cached is not None:
        return {**result, **cached, "near": result["near"] or cached.get("near", [])}

    def request(api, **params):
        return etymology_api(api, deadline, canceled, **params)

    deadline = time.monotonic() + 8
    failed = False
    candidates = list(dict.fromkeys([requested, word, *bases]))[:4]
    for api, titles in (
        (WIKTIONARY_API, candidates),
        (WIKIPEDIA_API, [requested, *bases[:1]]),
    ):
        for title in titles:
            if canceled():
                return result
            try:
                pages, urls, resolved = wiki_etymology(title, api, request)
            except (EtymologyUnavailable, KeyError, TypeError, ValueError):
                failed = True
                break
            if pages:
                answer = {"title": resolved, "pages": pages, "urls": urls}
                if not canceled():
                    cached_etymology(requested, answer)
                    if requested != resolved:
                        cached_etymology(resolved, answer)
                return {**result, **answer}
        if failed:
            break
    if failed:
        result["unavailable"] = True
    if not result["near"] and not canceled():
        try:
            result["near"] = define_answer(q)["near"]
        except (OSError, sqlite3.Error):
            pass
    if not failed and not canceled():
        cached_etymology(requested, {"pages": [], "urls": [], "near": result["near"]})
    return result


def etymology_chunks(body):
    limit = 480
    page = ""
    # Keep initials and common abbreviations attached to the following text.
    sentences = re.split(r"(?<!\b[A-Z]\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bcf\.)(?<=[.!?])\s+(?=[A-Z“\"])", body)
    for sentence in sentences:
        if page and len(page) + len(sentence) + 1 > limit:
            yield page
            page = ""
        if len(sentence) > limit:
            chunks = textwrap.wrap(sentence, width=limit, break_on_hyphens=False)
            yield from chunks[:-1]
            page = chunks[-1]
        else:
            page = f"{page} {sentence}" if page else sentence
    if page:
        yield page


def main():
    import sys
    sys.path.append(str(Path(__file__).resolve().parents[2] / "core/lib"))
    from quick_args import Parser
    parser = Parser(prog="bro dictionary", description="Look up a word offline.")
    parser.add_argument("action", choices=LOOKUPS)
    parser.add_argument("word", nargs="+")
    args = parser.parse_args()
    query = " ".join(args.word)
    try:
        if args.action == "define":
            result = define_answer(query)
        else:
            result = local_etymology_answer(*etymology_candidates(query))
    except (OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Dictionary unavailable: {exc}\n")
    if not result["pages"]:
        parser.exit(1, f"No offline entry for {query}.\n")
    for title, body in result["pages"]:
        print(f"{title}\n{body}\n")
    for url in dict.fromkeys(result.get("urls", [])):
        if url:
            print(url)


if __name__ == "__main__":
    main()

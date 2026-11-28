#!/usr/bin/env python3
"""Find (and optionally fix) British spellings. Usage: amspell.py [--fix] [--words-only] PATH...
Skips .git, build output, vendored sources, binary files. Case-preserving whole-word replacement."""
import os, re, sys

STEMS = {  # british stem -> american stem; suffixes allowed after
    "colour": "color", "flavour": "flavor", "behaviour": "behavior", "favour": "favor",
    "honour": "honor", "labour": "labor", "neighbour": "neighbor", "humour": "humor",
    "rumour": "rumor", "vapour": "vapor", "armour": "armor", "harbour": "harbor",
    "vigour": "vigor", "endeavour": "endeavor", "splendour": "splendor", "odour": "odor",
    "saviour": "savior", "parlour": "parlor", "glamour": "glamor", "rigour": "rigor",
    "manoeuvr": "maneuver", "sceptic": "skeptic", "aluminium": "aluminum", "jewellery": "jewelry",
}
SUFFIX = r"(?:s|ed|ing|ful|fully|less|ise|ize|ised|ized|ising|izing|able|ably|al|ally|ite|ites|er|ers|ist|ists|ation|ations|ite|ish|y|ism|isms)?"
WORDS = {
    "centre": "center", "centres": "centers", "centred": "centered", "centring": "centering",
    "metre": "meter", "metres": "meters", "litre": "liter", "litres": "liters",
    "fibre": "fiber", "fibres": "fibers", "theatre": "theater", "theatres": "theaters",
    "grey": "gray", "greys": "grays", "greyed": "grayed", "greyish": "grayish", "greyscale": "grayscale",
    "catalogue": "catalog", "catalogues": "catalogs", "catalogued": "cataloged",
    "analyse": "analyze", "analyses_v": None, "analysed": "analyzed", "analysing": "analyzing",
    "paralyse": "paralyze", "paralysed": "paralyzed", "catalyse": "catalyze",
    "whilst": "while", "amongst": "among", "artefact": "artifact", "artefacts": "artifacts",
    "judgement": "judgment", "judgements": "judgments", "ageing": "aging",
    "licence": "license", "licences": "licenses", "defence": "defense", "offence": "offense",
    "programme": "program", "programmes": "programs", "tyre": "tire", "tyres": "tires",
    "cheque": "check", "practise": "practice", "practised": "practiced", "practising": "practicing",
    "fulfil": "fulfill", "fulfils": "fulfills", "fulfilment": "fulfillment", "enrol": "enroll",
    "enrolment": "enrollment", "instalment": "installment", "skilful": "skillful",
    "wilful": "willful", "storey": "story", "plough": "plow", "draught": "draft",
    "mould": "mold", "moulds": "molds", "smoulder": "smolder", "kerb": "curb",
    "enquiry": "inquiry", "enquiries": "inquiries", "orientated": "oriented",
    "dialled": "dialed", "dialling": "dialing", "pyjamas": "pajamas", "gaol": "jail",
    "towards": None, "learnt": "learned", "spelt": "spelled", "dreamt": "dreamed",
    "burnt": None, "speciality": "specialty", "specialities": "specialties", "maths": "math",
    "aeroplane": "airplane", "cosy": "cozy", "doughnut": None, "sulphur": "sulfur",
    "anaesthetic": "anesthetic", "encyclopaedia": "encyclopedia", "foetus": "fetus",
}
# doubled-l before -ed/-ing/-er (US single l)
DOUBLE_L = ["travel", "cancel", "model", "label", "signal", "level", "tunnel", "fuel", "marshal",
            "channel", "panel", "pixel", "total", "counsel", "dial", "duel", "equal", "jewel",
            "label", "libel", "marvel", "parcel", "pedal", "quarrel", "revel", "rival", "shovel",
            "shrivel", "snorkel", "spiral", "swivel", "tinsel", "towel", "trowel", "unravel",
            "bevel", "chisel", "dishevel", "enamel", "funnel", "grovel", "kernel", "medal",
            "barrel", "cudgel", "gravel", "initial", "yodel", "shrivel"]
# -ise verbs that are -ize in US (stems)
ISE = ["optim", "minim", "maxim", "real", "recogn", "organ", "initial", "normal", "priorit",
       "synchron", "custom", "quant", "serial", "deserial", "visual", "author", "final", "util",
       "summar", "categor", "standard", "stabil", "central", "capital", "emphas", "apolog",
       "critic", "memor", "special", "general", "parametr", "raster", "sanit", "harmon", "local",
       "material", "neutral", "penal", "polar", "random", "token", "vector", "virtual", "amort",
       "equal", "digit", "legal", "mobil", "modern", "personal", "public", "social", "symbol",
       "sympath", "theor", "character", "marginal", "monet", "pressur", "privat", "rational",
       "scrutin", "sensit", "subsid", "trivial", "uniform", "linear", "regular", "canonical",
       "lexical", "util", "fertil", "steril", "hospital", "item", "jeopard", "agon", "familiar",
       "standard", "accessor", "monopol", "colon", "dramat", "energ", "global", "hypothes",
       "ideal", "immun", "industrial", "internal", "jeopard", "magnet", "mesmer", "metabol",
       "miniatur", "national", "naturalis_", "optim", "patron", "plagiar", "popular", "proselyt",
       "pulver", "satir", "scandal", "solemn", "special", "stigmat", "subsid", "summar",
       "tantal", "temp", "terror", "trivial", "underutil", "upsiz", "vapor", "visual", "womani",
       "anonym", "atom", "binar", "colour", "color", "containeri", "cryst", "decentral", "desensit",
       "despecial", "dual", "factor", "formal", "human", "hybrid", "instit", "internationa",
       "italic", "legitim", "liberal", "material", "maxim", "minim", "mobil", "motor", "normal",
       "parallel", "paramet", "person", "philosoph", "prioritis", "real", "recogn", "reorgan",
       "re-initial", "reinitial", "resynchron", "revital", "serial", "spatial", "subpixel",
       "synthes", "texturis", "unrecogn", "unoptim", "unorgan", "unnormal", "uncategor",
       "unserial", "unsynchron", "denormal", "renormal", "resynch", "recolour", "recolor"]
ISE = sorted(set(s for s in ISE if not s.endswith("_")), key=len, reverse=True)
ISE_SUF = {"ise": "ize", "ises": "izes", "ised": "ized", "ising": "izing", "iser": "izer",
           "isers": "izers", "isation": "ization", "isations": "izations", "isable": "izable"}

pats = []
stem_re = re.compile(r"\b(" + "|".join(STEMS) + r")(" + SUFFIX[3:-2] + r")?\b", re.I)
words_re = re.compile(r"\b(" + "|".join(k for k, v in WORDS.items() if v) + r")\b", re.I)
dl_re = re.compile(r"\b(" + "|".join(sorted(set(DOUBLE_L), key=len, reverse=True)) + r")l(ed|ing|er|ers)\b", re.I)
ise_re = re.compile(r"\b(" + "|".join(ISE) + r")(" + "|".join(sorted(ISE_SUF, key=len, reverse=True)) + r")\b", re.I)
# exceptions that are fine in US English
OK = {"realise_", "advertis", "compris", "exercis", "surpris", "promis", "devis", "revis",
      "supervis", "televis", "improvis", "expertis", "franchis", "merchandis", "enterpris",
      "premis", "despis", "chastis", "excis", "incis", "circumcis", "disguis", "apprais",
      "modeller_"}
# kept in US too: "controller", "traveler" (US single l), "labeled". "modeling". "signaling".
# "-ll" US exceptions: "cancellation" is US standard; "marshalled"? (US marshaled). "initialled".
KEEP_DL = {"cancellation", "cancellations"}

def preserve(src, dst):
    if src.isupper(): return dst.upper()
    if src[0].isupper(): return dst[0].upper() + dst[1:]
    return dst

def fix_line(line):
    hits = []
    def s(m):
        stem, suf = m.group(1), m.group(2) or ""
        new = preserve(stem, STEMS[stem.lower()]) + suf
        hits.append((m.group(0), new)); return new
    def w(m):
        new = preserve(m.group(1), WORDS[m.group(1).lower()]); hits.append((m.group(0), new)); return new
    def d(m):
        new = m.group(1) + m.group(2); hits.append((m.group(0), new)); return new
    def i(m):
        new = m.group(1) + preserve(m.group(2), ISE_SUF[m.group(2).lower()]); hits.append((m.group(0), new)); return new
    line = stem_re.sub(s, line); line = words_re.sub(w, line)
    line = dl_re.sub(d, line); line = ise_re.sub(i, line)
    return line, hits

SKIP_DIRS = {".git", "node_modules", "build", "hyprland-src", "__pycache__", "raw", "shots", "results",
             "subprojects", "vendor", "third_party", ".cache", "target", "dist", "out"}
TEXT_EXT = None

def is_text(p):
    try:
        with open(p, "rb") as f: b = f.read(4096)
    except OSError: return False
    return b"\0" not in b

def main():
    args = sys.argv[1:]; fix = "--fix" in args; args = [a for a in args if not a.startswith("--")]
    total = {}
    for root in args:
        paths = [root] if os.path.isfile(root) else (
            os.path.join(dp, f) for dp, dns, fs in os.walk(root)
            for _ in [dns.__setitem__(slice(None), [d for d in dns if d not in SKIP_DIRS])] for f in fs)
        for p in paths:
            if os.path.islink(p) or not is_text(p) or os.path.getsize(p) > 2_000_000: continue
            if re.search(r"\.(bak|orig|jsonl|svg|png|jpe?g|webp|mp4|so|o|bin|lock)$|\.bak-", p): continue
            try: txt = open(p, encoding="utf-8").read()
            except (UnicodeDecodeError, OSError): continue
            out, n = [], []
            for ln, line in enumerate(txt.splitlines(keepends=True), 1):
                new, hits = fix_line(line); out.append(new)
                for h in hits: n.append((ln, h))
            if n:
                total[p] = n
                if fix: open(p, "w", encoding="utf-8").write("".join(out))
    for p, n in total.items():
        print(f"{len(n):4d} {p}: " + ", ".join(sorted({f'{a}->{b}' for _, (a, b) in n}))[:300])
    print("TOTAL", sum(len(n) for n in total.values()), "in", len(total), "files", "(fixed)" if fix else "")

main()

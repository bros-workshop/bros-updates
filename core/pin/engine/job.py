"""One print job: choose what to send, send it once, and stay until the paper is out."""
from contextlib import contextmanager
import re
import shlex
import socket
import threading
import time

from . import pages
from .ipp import (BOOL, CANCEL_JOB, COLLECTION, CREATE_JOB, ENUM, GET_JOB, INT, KEYWORD, MIME, NAME,
                  PRINT_JOB, SEND_DOCUMENT, Printer, Refused, SignIn, Unreachable, many, reasons)

OK, HOLD, CANCEL, RETRY = 0, 3, 5, 6  # What a CUPS backend may answer.
SIGN_IN, NO_READ = "account-info-needed", "document-unreadable"
PDF, PWG, URF = "application/pdf", "image/pwg-raster", "image/urf"
CHECK = ("printer-uuid", "printer-name", "printer-make-and-model", "printer-state", "printer-state-reasons",
         "printer-is-accepting-jobs", "ipp-versions-supported", "document-format-supported", "operations-supported")
FACTS = CHECK + (
    "copies-supported", "job-creation-attributes-supported", "media-col-supported", "media-size-supported",
    "media-source-supported", "media-type-supported", "media-supported", "multiple-document-handling-supported",
    "output-bin-supported", "print-color-mode-supported", "print-color-mode-default", "print-quality-supported",
    "print-scaling-supported", "finishings-supported", "sides-supported", "sides-default", "urf-supported",
    "pwg-raster-document-resolution-supported", "pwg-raster-document-type-supported",
    "pwg-raster-document-sheet-back")
UNREADABLE = {0x040a, 0x0411, 0x040f, 0x0410}  # The printer can't read this kind of document.
BUSY = {0x0404, 0x0500, 0x0502, 0x0505, 0x0506, 0x0507}  # Nothing was taken. Try again later.


class Unreadable(Exception):
    """The printer took the job, printed nothing, and said it can't read the pages."""


class Canceled(BaseException):
    """The person canceled here."""


def name(keyword):
    """The option name CUPS gives a printer keyword: tray-1 is Tray1."""
    return re.sub(r"-([A-Za-z0-9])", lambda m: m[1].upper(), keyword[:1].upper() + keyword[1:])


class Choices:
    """What the app asked for, in either of the two dialects apps use."""

    def __init__(self, text, description=""):
        try:
            words = shlex.split(text)
        except ValueError:
            words = text.split()
        self.said = dict(word.partition("=")[::2] for word in words)
        self.usual = dict(re.findall(r"(?m)^\*Default(\w+):\s*(\S+)", description))
        self.finishing = re.findall(r'(?m)^\*cupsIPPFinishings (\d+)/[^:]*:\s*"\*(\w+) (\S+)"', description)

    def get(self, ipp, ppd="", table=None, offered=None):
        """The printer's own keyword for a choice, or nothing if it doesn't offer it."""
        value = self.said.get(ipp)
        if value is None and ppd:
            value = self.said.get(ppd, self.usual.get(ppd))
            if table is not None:
                value = table.get(value)
            elif value is not None:
                value = next((item for item in many(offered) if isinstance(item, str) and name(item) == value), None)
        return value if value is not None and (offered is None or value in many(offered)) else None


SIDES = {"None": "one-sided", "DuplexNoTumble": "two-sided-long-edge", "DuplexTumble": "two-sided-short-edge"}
TINTS = {"Gray": "monochrome", "FastGray": "monochrome", "Gray16": "monochrome", "DeviceGray": "monochrome",
         "RGB": "color", "CMYK": "color", "AdobeRGB": "color"}
QUALITY = {"Draft": 3, "Normal": 4, "High": 5}


def sheet(facts, size):
    """The printer's own numbers for the paper these pages were laid out on. They match within a millimeter."""
    flat = tuple(sorted(size))
    for row in many(facts.get("media-size-supported")):
        if isinstance(row, dict) and type(row.get("x-dimension")) is int and type(row.get("y-dimension")) is int:
            offered = row["x-dimension"], row["y-dimension"]
            if all(abs(a - b) <= 100 for a, b in zip(sorted(offered), flat)):
                return offered
    return flat


def named(facts, size):
    """The same paper by name, for a printer that takes nothing else."""
    for item in many(facts.get("media-supported")):
        if isinstance(item, str) and (match := re.search(r"_([\d.]+)x([\d.]+)(in|mm)$", item)):
            unit = 2540 if match[3] == "in" else 100
            if all(abs(float(match[at]) * unit - size[at - 1]) <= 100 for at in (1, 2)):
                return item


def ticket(facts, choices, size, kind, copies):
    """Return the job's settings for the printer and, for drawn pages, the drawing plan."""
    can = set(many(facts.get("job-creation-attributes-supported")))

    def able(key):
        return not can or key in can

    size, rows, column = sheet(facts, size), [], {}
    sides = choices.get("sides", "Duplex", SIDES, facts.get("sides-supported"))
    tint = choices.get("print-color-mode", "ColorModel", TINTS, facts.get("print-color-mode-supported"))
    try:
        quality = int(choices.said.get("print-quality") or QUALITY.get(choices.said.get("cupsPrintQuality"), 0))
    except ValueError:
        quality = 0
    if quality not in many(facts.get("print-quality-supported")):
        quality = 0

    column["media-size"] = (COLLECTION, {"x-dimension": (INT, size[0]), "y-dimension": (INT, size[1])})
    source = choices.get("media-source", "InputSlot", None, facts.get("media-source-supported"))
    paper = choices.get("media-type", "MediaType", None, facts.get("media-type-supported"))
    if source:
        column["media-source"] = (KEYWORD, source)
    if paper:
        column["media-type"] = (KEYWORD, paper)
    if re.search(r"(?i)borderless|fullbleed", choices.said.get("PageSize", "")):
        for edge in ("top", "bottom", "left", "right"):
            column[f"media-{edge}-margin"] = (INT, 0)
    known = set(many(facts.get("media-col-supported")))
    column = {key: value for key, value in column.items() if not known or key in known}
    if able("media-col") and "media-size" in column:
        rows.append((COLLECTION, "media-col", column))
    elif paper := named(facts, size):
        rows.append((KEYWORD, "media", paper))
    if sides and able("sides"):
        rows.append((KEYWORD, "sides", sides))
    if tint and able("print-color-mode"):
        rows.append((KEYWORD, "print-color-mode", tint))
    if quality and able("print-quality"):
        rows.append((ENUM, "print-quality", quality))
    # The pages already sit on the right paper. Without this, some printers shrink them a little more.
    if "none" in many(facts.get("print-scaling-supported")):
        rows.append((KEYWORD, "print-scaling", "none"))
    tray = choices.get("output-bin", "OutputBin", None, facts.get("output-bin-supported"))
    if tray and able("output-bin"):
        rows.append((KEYWORD, "output-bin", tray))
    finishing = [int(number) for number, option, value in choices.finishing if choices.said.get(option) == value]
    finishing = [number for number in finishing if number in many(facts.get("finishings-supported"))]
    if finishing:
        rows.append((ENUM, "finishings", finishing))
    if kind == PDF:
        if copies > 1:
            rows.append((INT, "copies", copies))
            whole = "separate-documents-collated-copies"
            if (whole in many(facts.get("multiple-document-handling-supported"))
                    and choices.said.get("Collate", choices.said.get("collate", "true")).lower() == "true"):
                rows.append((KEYWORD, "multiple-document-handling", whole))
        return rows, None

    urf = [item.upper() for item in many(facts.get("urf-supported"))]
    types = many(facts.get("pwg-raster-document-type-supported"))
    back = "normal"
    if kind == URF:
        dpis = [(int(dpi),) * 2 for item in urf if item.startswith("RS") for dpi in re.findall(r"\d+", item)]
        has_color = any(item.startswith("SRGB24") for item in urf)
        has_gray = any(item.startswith("W8") for item in urf)
        back = {"DM2": "flipped", "DM3": "rotated", "DM4": "manual-tumble"}.get(
            next((item for item in urf if item.startswith("DM")), ""), "normal")
    else:
        dpis = [item[:2] for item in many(facts.get("pwg-raster-document-resolution-supported"))
                if isinstance(item, tuple) and item[2] == 3]
        has_color, has_gray = "srgb_8" in types, "sgray_8" in types
        back = facts.get("pwg-raster-document-sheet-back") or "normal"
    dpis = sorted(set(dpis)) or [(300, 300)]
    color = has_color and (tint or facts.get("print-color-mode-default")) != "monochrome" or not has_gray and has_color
    # 600 dots per inch keeps black text sharp. Color photos look the same at 300 and print much sooner.
    top = [dpi for dpi in dpis if max(dpi) <= 600] or dpis[:1]
    near = [dpi for dpi in top if max(dpi) <= 300] or top
    dpi = near[0] if quality == 3 else top[-1] if quality == 5 or not color else near[-1]
    width, length = size
    return rows, pages.Plan(kind, dpi, color, (width, length), sides or facts.get("sides-default") or "one-sided",
                            back, quality, copies)


class Job:
    def __init__(self, printer, facts, source, choices, copies, user, tell, shown=(),
                 wait=time.sleep, clock=time.monotonic):
        self.printer, self.facts, self.source = printer, facts, source
        self.choices, self.copies, self.user = choices, copies, user
        self.tell, self.wait, self.now = tell, wait, clock
        self.number, self.sent, self.moved = None, False, clock()
        self.shown = {item for item in reasons(shown) if item in TROUBLE}

    def who(self):
        return [(NAME, "requesting-user-name", self.user)] if self.user else []

    def offer(self, kind, count, size, copies):
        """Send the pages in one format. Return only when the printer has all of them."""
        rows, plan = ticket(self.facts, self.choices, size, kind, copies)
        able = many(self.facts.get("operations-supported"))
        two_steps = CREATE_JOB in able and SEND_DOCUMENT in able
        # A name is all a shared printer's screen shows, so it never carries the document's own.
        intro = [*self.who(), (NAME, "job-name", "Document")]
        # A printer that dislikes a setting gets the essential ones. Nothing has left yet.
        keep = ("media-col", "sides", "copies")
        for settings in (rows, [row for row in rows if row[1] in keep], [row for row in rows if row[1] == "copies"]):
            fields = [] if two_steps else [(MIME, "document-format", kind)]
            try:
                if two_steps:
                    self.number = self.taken(self.printer.call(CREATE_JOB, [*intro, *fields], settings))
                else:
                    with self.watch():
                        self.number = self.taken(self.printer.call(PRINT_JOB, [*intro, *fields], settings,
                                                                   self.pages(kind, count, plan)))
                    return
                break
            except Refused as no:
                if no.status not in (0x0400, 0x040b, 0x040e) or not settings:
                    raise
        fields = [(INT, "job-id", self.number), *self.who(), (MIME, "document-format", kind),
                  (BOOL, "last-document", True)]
        with self.watch():
            self.printer.call(SEND_DOCUMENT, fields, body=self.pages(kind, count, plan))

    def pages(self, kind, count, plan):
        def blocks(parts):
            for part in parts:
                # A drawn page is one long part. In blocks, a slow printer still shows that it's taking them.
                for at in range(0, len(part), 1 << 16):
                    self.sent, self.moved = True, self.now()
                    yield part[at:at + (1 << 16)]
        if kind == PDF:
            size = self.source.seek(0, 2)
            self.source.seek(0)
            return blocks(iter(lambda: self.source.read(1 << 16), b"")), size
        return blocks(pages.stream(self.source, count, plan))

    @contextmanager
    def watch(self):
        """While pages are leaving, a second connection says why the printer stopped taking them."""
        done, busy = threading.Event(), self.printer.http

        def look():
            aside = Printer(self.printer.uri, 5)
            while not done.wait(4):
                still, limit = self.now() - self.moved, 300
                try:
                    now = aside.ask(["printer-state", "printer-state-reasons"])
                    self.show(trouble(now))
                    # Out of paper waits for a person. A printer that says it's printing gets an hour for one block.
                    if now.get("printer-state") == 5 or any(not item.endswith("low") for item in trouble(now)):
                        limit = None
                    elif now.get("printer-state") != 3:
                        limit = 3600
                except (Unreachable, Refused, SignIn):
                    if still > 20:  # Many printers answer one caller at a time.
                        self.show({"offline"})
                if limit and still > limit and busy.sock:
                    busy.sock.shutdown(socket.SHUT_RDWR)
                    return
        helper = threading.Thread(target=look, daemon=True)
        self.moved = self.now()
        helper.start()
        try:
            yield
        finally:
            done.set()
            helper.join(6)

    @staticmethod
    def taken(groups):
        for group in groups[1:]:
            if type(group.get("job-id")) is int:
                return group["job-id"]
        raise Unreachable("No job number")

    def show(self, now):
        """Tell the queue what changed, in the printer's own reason words. Hardware puts them in plain English."""
        now = set(now)
        for word, rows in (("+", now - self.shown), ("-", self.shown - now)):
            if rows:
                self.tell("STATE: " + word + ",".join(
                    item + ("-warning" if item.endswith("low") else "-error") for item in sorted(rows)))
        self.shown = now

    def follow(self):
        """Stay until the printer is done. Return True when it says every page came out."""
        if GET_JOB not in many(self.facts.get("operations-supported")):
            return True
        pause, lost = 0.3, None
        while True:
            try:
                fields = [(INT, "job-id", self.number), *self.who(), (KEYWORD, "requested-attributes", [
                    "job-state", "job-state-reasons", "job-impressions-completed", "job-media-sheets-completed"])]
                job = {}
                for group in self.printer.call(GET_JOB, fields)[1:]:
                    job.update(group)
                state, why = job.get("job-state"), reasons(job.get("job-state-reasons"))
                self.show(trouble(self.printer.ask(["printer-state-reasons"])))
                lost = None
            except Refused as no:
                if no.status in (0x0406, 0x0407) and lost is None:
                    return True  # Some printers forget a job as soon as it's finished.
                return False
            except Unreachable:
                lost = lost or self.now()
                self.show({"offline"})
                if self.now() - lost > 300:
                    return False
                self.wait(5)
                continue
            if state == 9:
                return "job-completed-with-errors" not in why
            if state == 7:
                raise Canceled
            if state == 8:
                out = max(value if type(value) is int else 0 for value in (
                    job.get("job-impressions-completed"), job.get("job-media-sheets-completed")))
                if not out and any("format" in item or "unprintable" in item for item in why):
                    raise Unreadable
                self.why(why)
                return False
            if state == 4:
                return True  # Waiting for a PIN at the printer.
            self.wait(pause)
            pause = min(pause * 1.4, 5)

    def why(self, words):
        """Notices read the queue's reasons, so the cause goes there and the next good job clears it."""
        for item in words:
            if item.startswith(("account-", "document-")):
                self.tell("STATE: +" + (SIGN_IN if item.startswith("account-") else NO_READ) + "-error")
                return

    def stop(self):
        if self.number is not None:
            try:
                self.printer.call(CANCEL_JOB, [(INT, "job-id", self.number), *self.who()])
            except (Unreachable, Refused, SignIn):
                pass

    def run(self, kinds, prefer_drawn=lambda: None):
        """Try each format the printer reads. Move on only while no page can have come out."""
        count, size = pages.describe(self.source)
        for at, kind in enumerate(kinds):
            more = at + 1 < len(kinds)
            self.number, self.sent = None, False
            try:
                # A printer that can't count copies of a PDF gets the PDF again.
                most = self.facts.get("copies-supported")
                counts = kind != PDF or self.copies == 1 or isinstance(most, tuple) and most[1] >= self.copies
                if not counts and more:
                    continue
                for _ in range(1 if counts else self.copies):
                    self.offer(kind, count, size, self.copies if counts else 1)
                    if not self.follow():
                        return HOLD
                return OK
            except Unreadable:
                prefer_drawn() if more else self.why([NO_READ])
            except Canceled:
                self.stop()
                return CANCEL
            except pages.Undrawable:
                self.stop()
                if self.sent:
                    return HOLD
                raise
            except SignIn:
                self.why([SIGN_IN])
                return HOLD
            except Refused as no:
                if no.status in UNREADABLE and more:
                    self.stop()
                    prefer_drawn()
                elif no.status in BUSY and not self.sent:
                    return RETRY
                else:
                    if no.status in UNREADABLE:
                        self.why([NO_READ])
                    return HOLD
            except Unreachable:
                return HOLD if self.sent or self.number is not None else RETRY
        return HOLD


# Printer reasons that stop paper or need a person. Hardware has the plain words for each.
TROUBLE = {"media-empty", "media-needed", "media-jam", "cover-open", "door-open", "interlock-open",
           "input-tray-missing", "output-tray-missing", "output-area-full", "toner-empty", "marker-supply-empty",
           "toner-low", "marker-supply-low", "marker-waste-full", "fuser-over-temp"}


def trouble(facts):
    return [item for item in reasons(facts.get("printer-state-reasons")) if item in TROUBLE]

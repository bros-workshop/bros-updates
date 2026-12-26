"""BrOS's print engine against a pretend printer on this PC. Real backend, real pages, no network."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
from itertools import count
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from uuid import UUID

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core.pin.engine import ipp, job, mdns, pages
from hardware.lib import printing

UID = "af57ad1c-61de-463d-bbdc-eb1acae947e6"
QUEUE = "Office-bros-" + sha256(UUID(UID).bytes).hexdigest()[:24]
SECRET = "Private title"
READY = 'import sys, pathlib; sys.path.insert(0, sys.argv.pop(1)); import print_backend as b; ' \
        'b.STATE = pathlib.Path(sys.argv.pop(1)); b.IPP = str(b.STATE / "cups-ipp"); b.ENGINE = sys.path[0]; b.FIELDS = sys.path[0] + "/printer-info.test"; sys.exit(b.main())'


def paper(pages=1, size=(612, 792)):
    """A PDF with a black corner mark: an inch wide, half an inch tall, half an inch from the top left."""
    mark = b"0 g 36 %d 72 36 re f" % (size[1] - 72)
    parts = [b"<</Type/Catalog/Pages 2 0 R>>",
             b"<</Type/Pages/Count %d/Kids[%s]>>" % (pages, b"4 0 R " * pages),
             b"<</Length %d>>stream\n%s\nendstream" % (len(mark), mark),
             b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 %d %d]/Contents 3 0 R>>" % size]
    out, at = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (number, part)
    table = b"".join(b"%010d 00000 n \n" % spot for spot in at)
    return out + b"xref\n0 5\n0000000000 65535 f \n" + table + b"trailer<</Size 5/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(out)


class Printer(ThreadingHTTPServer):
    """Takes jobs, keeps their pages, and misbehaves on request."""
    daemon_threads = True

    def __init__(self, kinds):
        super().__init__(("127.0.0.1", 0), Answer)
        self.kinds, self.jobs, self.asked = kinds, [], []
        self.now, self.trouble = 9, []           # The job's state once its pages are in, and the printer's.
        self.cannot, self.refuse = set(), {}     # Formats it takes and then can't read. Operation to status.
        self.drop, self.lock = False, False
        self.uri = f"ipp://127.0.0.1:{self.server_port}/ipp/print"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, request, address):
        pass

    def facts(self):
        k = ipp.KEYWORD
        return [(ipp.URI, "printer-uuid", "urn:uuid:" + UID), (ipp.ENUM, "printer-state", 3),
                (k, "printer-state-reasons", self.trouble or ["none"]), (ipp.BOOL, "printer-is-accepting-jobs", True),
                (k, "ipp-versions-supported", ["1.1", "2.0"]), (ipp.MIME, "document-format-supported", self.kinds),
                (ipp.ENUM, "operations-supported", [2, 4, 5, 6, 8, 9, 11]),
                (k, "sides-supported", ["one-sided", "two-sided-long-edge"]),
                (k, "print-color-mode-supported", ["color", "monochrome"]), (k, "print-scaling-supported", ["auto", "none"]),
                (k, "media-source-supported", ["auto", "tray-2"]), (k, "urf-supported", ["W8", "SRGB24", "RS300-600", "DM1"]),
                (ipp.COLLECTION, "media-size-supported", [{"x-dimension": (ipp.INT, 21590), "y-dimension": (ipp.INT, 27940)}])]


class Answer(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def body(self):
        if "Content-Length" in self.headers:
            return self.rfile.read(int(self.headers["Content-Length"]))
        parts = []
        while size := int(self.rfile.readline(), 16):
            parts.append(self.rfile.read(size))
            self.rfile.readline()
        self.rfile.readline()
        return b"".join(parts)

    def do_POST(self):
        printer = self.server
        if self.headers.get("Transfer-Encoding") and printer.drop:
            self.rfile.read(64)
            return self.connection.shutdown(socket.SHUT_RDWR)
        data = self.body()
        operation, groups = ipp.reply(data)
        said = {key: value for group in groups for key, value in group.items()}
        printer.asked.append((operation, said))
        rows, status = [], printer.refuse.get(operation, 0)
        if operation == ipp.GET_PRINTER:
            rows = [(4, printer.facts())]
        elif printer.lock:
            self.send_response(401)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        elif status:
            pass
        elif operation == ipp.CREATE_JOB:
            printer.jobs.append({"settings": said, "state": 3, "why": ["none"], "pages": b""})
            rows = [(2, [(ipp.INT, "job-id", len(printer.jobs))])]
        elif operation == ipp.SEND_DOCUMENT:
            work, kind = printer.jobs[said["job-id"] - 1], said["document-format"]
            mark = {job.PDF: b"%PDF", job.URF: b"UNIRAST\0", job.PWG: b"RaS2"}[kind]
            work.update(kind=kind, pages=data[data.index(mark):], state=printer.now)
            if kind in printer.cannot:
                work.update(state=8, why=["document-format-error"])
        elif operation == ipp.CANCEL_JOB:
            printer.jobs[said["job-id"] - 1]["state"] = 7
        elif operation == ipp.GET_JOB:
            work = printer.jobs[said["job-id"] - 1]
            rows = [(2, [(ipp.ENUM, "job-state", work["state"]), (ipp.KEYWORD, "job-state-reasons", work["why"])])]
        out = data[:2] + struct.pack(">H", status) + data[4:8] + b"\1" + ipp.put(
            ipp.CHARSET, "attributes-charset", "utf-8") + ipp.put(ipp.LANGUAGE, "attributes-natural-language", "en")
        for tag, fields in rows:
            out += bytes([tag]) + b"".join(ipp.put(*row) for row in fields)
        self.send_response(200)
        self.send_header("Content-Length", str(len(out) + 1))
        self.end_headers()
        self.wfile.write(out + b"\3")


class Prints(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.numbers, self.program = count(1), ROOT / "core/pin"
        self.document = self.state / "document.pdf"
        self.document.write_bytes(paper(2))

    def printer(self, *kinds):
        printer = Printer(list(kinds))
        self.addCleanup(printer.server_close)
        self.addCleanup(printer.shutdown)
        return printer

    def start(self, printer, options="", copies=1):
        return subprocess.Popen(
            [sys.executable, "-IB", "-c", READY, str(self.program), str(self.state),
             str(next(self.numbers)), "someone", SECRET, str(copies), options, str(self.document)],
            env={"PATH": "/usr/bin", "DEVICE_URI": "bros" + printer.uri, "PRINTER": QUEUE,
                 "FINAL_CONTENT_TYPE": "application/pdf"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def send(self, printer, options="", copies=1):
        work = self.start(printer, options, copies)
        said = work.communicate(timeout=40)[1]
        self.assertNotIn(SECRET, said)
        self.assertNotIn("Traceback", said)
        return work.returncode, said

    def test_a_pdf_printer_gets_the_pages_once_with_the_choices_and_no_title(self):
        printer = self.printer(job.PDF, job.URF)
        code, _ = self.send(printer, "InputSlot=Tray2 sides=two-sided-long-edge print-color-mode=monochrome", copies=1)
        self.assertEqual(code, job.OK)
        work, = printer.jobs
        self.assertEqual(work["pages"], self.document.read_bytes())
        self.assertNotIn(SECRET, str(printer.asked))
        self.assertNotIn("someone", str(printer.asked))
        self.assertEqual((work["settings"]["sides"], work["settings"]["print-color-mode"]), ("two-sided-long-edge", "monochrome"))
        self.assertEqual(work["settings"]["media-col"], {
            "media-size": {"x-dimension": 21590, "y-dimension": 27940}, "media-source": "tray-2"})

    def test_a_printer_that_cannot_read_the_pdf_gets_drawn_pages_now_and_next_time(self):
        printer = self.printer(job.PDF, job.URF)
        printer.cannot = {job.PDF}
        self.assertEqual(self.send(printer)[0], job.OK)
        self.assertEqual([work["kind"] for work in printer.jobs], [job.PDF, job.URF])
        self.assertEqual(self.send(printer)[0], job.OK)
        self.assertEqual([work["kind"] for work in printer.jobs[2:]], [job.URF])
        # Two whole letter pages, right way up.
        data = printer.jobs[-1]["pages"]
        self.assertEqual(struct.unpack(">I", data[8:12])[0], 2)
        self.assertEqual(struct.unpack(">3I", data[24:36]), (2550, 3300, 300))

    def test_paper_out_is_named_and_cleared_and_the_job_finishes(self):
        printer = self.printer(job.PDF)
        printer.now, printer.trouble = 5, []
        work = self.start(printer)
        while not printer.jobs or not printer.jobs[0]["pages"]:
            time.sleep(.02)
        printer.trouble = ["media-empty-error"]
        self.assertIn("STATE: +media-empty-error", work.stderr.readline() + work.stderr.readline())
        printer.trouble = []
        self.assertEqual(work.stderr.readline().strip(), "STATE: -media-empty-error")
        printer.jobs[0]["state"] = 9
        work.communicate(timeout=20)
        work.stderr.close()
        self.assertEqual((work.returncode, len(printer.jobs)), (job.OK, 1))

    def test_nothing_is_ever_sent_twice_after_the_connection_drops(self):
        printer = self.printer(job.URF)
        printer.drop = True
        self.assertEqual(self.send(printer)[0], job.HOLD)
        self.assertEqual([operation for operation, _ in printer.asked].count(ipp.CREATE_JOB), 1)
        self.assertTrue(list(self.state.glob("*.held")))

    def test_a_printer_that_is_off_or_busy_keeps_the_job_waiting(self):
        printer = self.printer(job.PDF)
        printer.refuse = {ipp.CREATE_JOB: 0x0507}
        self.assertEqual(self.send(printer)[0], job.RETRY)
        printer.shutdown()
        printer.server_close()
        code, said = self.send(printer)
        self.assertEqual(code, job.RETRY)
        self.assertIn("+offline-error", said)

    def test_a_sign_in_is_named(self):
        printer = self.printer(job.PDF)
        printer.lock = True
        code, said = self.send(printer)
        self.assertEqual(code, job.HOLD)
        self.assertIn("STATE: +account-info-needed-error", said)

    def test_every_reason_the_engine_reports_has_plain_words(self):
        for item in job.TROUBLE | {job.SIGN_IN, job.NO_READ}:
            self.assertTrue(printing.HELP[printing._reason([item + "-error"])])

    def test_cancel_works_from_either_side(self):
        for here in (True, False):
            printer = self.printer(job.PDF)
            printer.now = 5
            work = self.start(printer)
            while not printer.jobs or not printer.jobs[0]["pages"]:
                time.sleep(.02)
            if here:
                work.send_signal(signal.SIGTERM)
            else:
                printer.jobs[0]["state"] = 7
            self.assertNotIn("Traceback", work.communicate(timeout=20)[1])
            self.assertEqual((work.returncode, printer.jobs[0]["state"]), (job.CANCEL, 7))

    def fallback(self):
        """Stand in for CUPS's own sender and count what it's given."""
        tool = self.state / "cups-ipp"
        tool.write_text('#!/bin/sh\nwc -c <"$6" >>"${0%/*}/fallback"\n')
        tool.chmod(0o755)
        return lambda: [int(size) for size in (self.state / "fallback").read_text().split()]

    def test_pages_the_engine_cannot_draw_go_to_cups_once(self):
        printer, sent = self.printer(job.PDF), self.fallback()
        self.document.write_bytes(b"not a document")
        self.assertEqual(self.send(printer)[0], job.OK)
        self.assertEqual((sent(), printer.jobs), ([14], []))

    def test_printing_still_works_after_undo_took_the_engine_away(self):
        printer, sent = self.printer(job.PDF, job.URF), self.fallback()
        self.program = self.state / "older"
        self.program.mkdir()
        for name in ("print_backend.py", "printer-info.test"):
            (self.program / name).write_bytes((ROOT / "core/pin" / name).read_bytes())
        self.assertEqual(self.send(printer)[0], job.OK)
        self.assertEqual((sent(), printer.jobs), ([self.document.stat().st_size], []))


class Slow(unittest.TestCase):
    """Printers that answer a byte at a time, never finish, or stop taking pages."""

    def serve(self, handle):
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)

        def talk():
            with server.accept()[0] as link:
                try:
                    link.recv(65536)
                    handle(link)
                except OSError:
                    pass
        threading.Thread(target=talk, daemon=True).start()
        return f"ipp://127.0.0.1:{server.getsockname()[1]}/ipp/print"

    def test_a_question_ends_on_time_however_slowly_the_answer_comes(self):
        def drip(link):
            link.sendall(first)
            while True:
                link.sendall(more)
                time.sleep(.2)
        head = b"HTTP/1.1 200 OK\r\nContent-Type: application/ipp\r\nContent-Length: 900000\r\n\r\n"
        for first, more in (head, b"\0"), (b"", b"HTTP/1.1 100 Continue\r\n\r\n"), (b"HTTP/1.1 200 O", b"K"):
            printer, start = ipp.Printer(self.serve(drip), 1), time.monotonic()
            with self.assertRaises(ipp.Unreachable):
                printer.ask(job.CHECK)
            self.assertLess(time.monotonic() - start, 2)

    def test_an_answer_without_end_is_dropped(self):
        def flood(link):
            link.sendall(first)
            while True:
                link.sendall(more)
        for first, more in ((b"HTTP/1.1 200 OK\r\nContent-Length: 4000000000\r\n\r\n", bytes(65536)),
                            (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n", b"ffff\r\n" + bytes(65535) + b"\r\n")):
            with self.assertRaisesRegex(ipp.Unreachable, "Too long"):
                ipp.Printer(self.serve(flood), 20).ask(job.CHECK)

    def test_only_a_printer_that_stopped_for_no_reason_loses_its_job(self):
        """A hundred seconds pass here for every real one."""
        over, says, cut = threading.Event(), {}, set()
        self.addCleanup(over.set)

        def stuck(link):
            over.wait(20)

        def moving(link):
            while not over.wait(.02) and link.recv(65536):
                pass

        def send(name, uri):
            printer = ipp.Printer(uri)
            work = job.Job(printer, {}, io.BytesIO(bytes(40 << 20)), job.Choices(""), 1, "", lambda _: None,
                           clock=lambda: time.monotonic() * 100)
            with self.assertRaises(ipp.Unreachable), work.watch():
                printer.call(ipp.SEND_DOCUMENT, body=work.pages(job.PDF, 1, None))
            if not over.is_set():
                cut.add(name)

        runs = []
        for name, handle, state, why in (("idle", stuck, 3, "toner-low-warning"), ("moving", moving, 3, "none"),
                                         ("printing", stuck, 4, "none"), ("empty", stuck, 3, "media-empty-error")):
            uri = self.serve(handle)
            says[uri] = {"printer-state": state, "printer-state-reasons": why}
            runs.append(threading.Thread(target=send, args=(name, uri), daemon=True))
        with patch.object(ipp.Printer, "ask", lambda printer, _names: says[printer.uri]):
            for run in runs:
                run.start()
            runs[0].join(10)
            time.sleep(.5)
            self.assertEqual(cut, {"idle"})
            over.set()
            for run in runs:
                run.join(10)


class Drawn(unittest.TestCase):
    def picture(self, plan, document):
        """Unpack one page the slow, obvious way."""
        with tempfile.TemporaryFile() as source:
            source.write(document)
            total, _ = pages.describe(source)
            data = b"".join(pages.stream(source, total, plan))
        width, length = plan.dots
        found, at = [], 4
        for _ in range(total):
            self.assertEqual(struct.unpack(">2I", data[at + 372:at + 380]), (width, length))
            at, rows = at + 1796, []
            while len(rows) < length:
                times, at, row = data[at] + 1, at + 1, b""
                while len(row) < width:
                    size, at = data[at], at + 1
                    if size < 128:
                        row, at = row + data[at:at + 1] * (size + 1), at + 1
                    else:
                        row, at = row + data[at:at + 257 - size], at + 257 - size
                self.assertEqual(len(row), width)
                rows += [row] * times
            found.append(rows)
        self.assertEqual(at, len(data))
        return found

    def test_size_place_and_direction_survive_on_portrait_landscape_and_the_back(self):
        plan = pages.Plan(job.PWG, (100, 100), False, (21590, 27940), "two-sided-long-edge", "rotated")

        def box(rows):
            dark = [y for y, row in enumerate(rows) if min(row) < 128]
            across = [x for x in range(850) if rows[(dark[0] + dark[-1]) // 2][x] < 128]
            return across[0], dark[0], across[-1] + 1, dark[-1] + 1
        front, back = self.picture(plan, paper(2))
        self.assertEqual(box(front), (50, 50, 150, 100))
        self.assertEqual(box(back), (700, 1000, 800, 1050))  # Half a turn: the printer turns it back.
        wide, = self.picture(pages.Plan(job.PWG, (100, 100), False, (21590, 27940)), paper(1, (792, 612)))
        self.assertEqual(box(wide), (50, 950, 100, 1050))


class Finds(unittest.TestCase):
    def test_a_printer_is_found_and_looked_up_without_any_service_running(self):
        def name(text):
            return b"".join(bytes([len(part)]) + part for part in text) + b"\0"

        def record(owner, kind, data):
            return name(owner) + struct.pack(">HHIH", kind, 1, 120, len(data)) + data
        kind, me, host = (b"_ipp", b"_tcp", b"local"), (b"Mr. Printer", b"_ipp", b"_tcp", b"local"), (b"office", b"local")
        records = [record(kind, mdns.PTR, name(me)), record(me, mdns.SRV, struct.pack(">3H", 0, 0, 631) + name(host)),
                   record(me, mdns.TXT, b"\x0crp=ipp/print"), record(host, mdns.A, b"\xc0\xa8\x01\x07"),
                   record((b"evil", b"local"), mdns.A, b"\x08\x08\x08\x08")]
        packet = struct.pack(">6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)
        heard = lambda *_: iter(mdns.answers(packet))
        with patch.object(mdns, "ask", side_effect=heard):
            self.assertEqual(mdns.find(), ["ipp://office.local:631/ipp/print"])
            self.assertEqual(mdns.resolve("Office.local."), ["192.168.1.7"])
            self.assertEqual(mdns.resolve("evil.local"), [])  # Only addresses on a home network are believed.
        for cut in range(len(packet)):
            list(mdns.answers(packet[:cut]))
        self.assertEqual(list(mdns.answers(struct.pack(">6H", 0, 0x8400, 0, 1, 0, 0) + b"\xc0\x0c" + bytes(12))), [])


if __name__ == "__main__":
    unittest.main()

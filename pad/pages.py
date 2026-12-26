"""The open sheet, prior pads and torn sheets share a single local transaction."""
import codecs
import fcntl
import os
from pathlib import Path
import sqlite3
import stat
import tempfile


def export_page(path, text, replace=False):
    # Never truncate an existing file, including a symlink or our own database.
    path = Path(path)
    if replace and path.is_file() and not path.is_symlink():
        # The dialog asked. The old copy stays whole until the new one is on disk.
        mode = path.stat().st_mode & 0o777
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            try:
                stream.write(text)
                stream.flush()
                os.fchmod(stream.fileno(), mode)
                os.fsync(stream.fileno())
                os.replace(temp, path)
            except BaseException:
                temp.unlink(missing_ok=True)
                raise
        return
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())


class Book:
    def __init__(self, folder):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = (folder / "writer.lock").open("a")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.db = sqlite3.connect(folder / "pages.sqlite3")
        self.sql = self.db.execute
        self.sql("PRAGMA synchronous=EXTRA")
        self.sql("CREATE TABLE IF NOT EXISTS pads (id INTEGER PRIMARY KEY, current INTEGER)")
        self.sql("""CREATE TABLE IF NOT EXISTS pages (
                    id INTEGER PRIMARY KEY, pad INTEGER, body TEXT DEFAULT '', torn INTEGER)""")
        self.sql("CREATE TABLE IF NOT EXISTS active (singleton INTEGER PRIMARY KEY CHECK(singleton=1), pad INTEGER)")
        if not self.sql("SELECT 1 FROM active").fetchone():
            with self.db:
                self.new_pad()

    def current(self):
        return self.sql("""SELECT pad, current FROM active JOIN pads ON pads.id=active.pad""").fetchone()

    def sheets(self):
        return [row[0] for row in self.sql(
            "SELECT id FROM pages WHERE pad=? AND torn IS NULL ORDER BY id", (self.current()[0],))]

    def view(self):
        pad, sheet = self.current()
        sheets = self.sheets()
        text = self.sql("SELECT body FROM pages WHERE id=?", (sheet,)).fetchone()[0]
        count = self.sql("SELECT count(*) FROM pages WHERE pad=? AND torn IS NOT NULL", (pad,)).fetchone()[0]
        return pad, sheets.index(sheet)+1, len(sheets), count, text

    def save(self, text):
        with self.db:
            self.sql("UPDATE pages SET body=? WHERE id=?", (text, self.current()[1]))

    def choices(self, torn):
        if torn:
            return self.sql("SELECT id, substr(body,1,100) FROM pages WHERE pad=? AND torn IS NOT NULL "
                            "ORDER BY torn DESC", (self.current()[0],)).fetchall()
        return self.sql("SELECT pads.id, substr(body,1,100) FROM pads JOIN pages ON current=pages.id "
                        "ORDER BY pads.id DESC").fetchall()

    def new_pad(self):
        pad = self.sql("INSERT INTO pads DEFAULT VALUES").lastrowid
        self.sql("INSERT OR REPLACE INTO active VALUES (1,?)", (pad,))
        self.new_page(pad)

    def new_page(self, pad):
        sheet = self.sql("INSERT INTO pages(pad) VALUES (?)", (pad,)).lastrowid
        self.sql("UPDATE pads SET current=? WHERE id=?", (sheet, pad))

    def move(self, action, target=None):
        # Read the destination before commit. If the read fails, the editor and
        # subsequent autosaves must still belong to the outgoing sheet.
        with self.db:
            old = self.current()
            self._select(action, target)
            if old != self.current():
                return self.view()

    def _select(self, action, target):
        pad, sheet = self.current()
        pages = self.sheets()
        index = pages.index(sheet)
        if action == "fresh":
            self.new_pad()
            return
        if action == "page":
            self.new_page(pad)
            return
        if action == "pads":
            if self.sql("SELECT 1 FROM pads WHERE id=?", (target,)).fetchone():
                self.sql("UPDATE active SET pad=?", (target,))
            return
        if action == "tear":
            self.sql("UPDATE pages SET torn=(SELECT coalesce(max(torn),0)+1 FROM pages) WHERE id=?", (sheet,))
            pages.pop(index)
            if not pages:
                self.new_page(pad)
                return
            target = pages[min(index, len(pages)-1)]
        elif action == "restore":
            scraps = self.choices(True)
            if not scraps:
                return
            if target is None:
                target = scraps[0][0]
            if target not in {row[0] for row in scraps}:
                return
            self.sql("UPDATE pages SET torn=NULL WHERE id=?", (target,))
        elif action in ("previous", "next"):
            index += 1 if action == "next" else -1
            if not 0 <= index < len(pages):
                return
            target = pages[index]
        else:
            raise ValueError(action)
        self.sql("UPDATE pads SET current=? WHERE id=?", (target, pad))


class TextFile:
    """A detached sheet. Never route its edits through the notebook."""
    LIMIT = 1024 * 1024

    def __init__(self, path):
        self.path = Path(path)
        self.raw, self.info = self.read()
        self.bom, self.encoding = b"", "utf-8"
        for marker, encoding in ((codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be"),
                                 (codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
                                 (codecs.BOM_UTF16_BE, "utf-16-be")):
            if self.raw.startswith(marker):
                self.bom, self.encoding = marker, encoding
                break
        try:
            self.text = self.raw[len(self.bom):].decode(self.encoding)
        except UnicodeDecodeError:
            try:  # A readme from an older Windows program. Every byte goes back as it came.
                self.text = (b"" if self.bom else self.raw).decode("cp1252")
            except UnicodeDecodeError:
                self.text = ""
            if not self.text:
                raise ValueError("This doesn’t look like plain text. Try another app.") from None
            self.encoding = "cp1252"
        if any(ord(c) < 32 and c not in "\r\n\t\f" for c in self.text):
            raise ValueError("This doesn’t look like plain text. Try another app.")
        # GTK keeps existing separators, including mixed ones. Return inserts LF.
        rest = self.text.replace("\r\n", "")
        self.newline = ("\r\n" if "\r\n" in self.text and "\n" not in rest and "\r" not in rest
                        else "\r" if "\r" in rest and "\n" not in self.text else "\n")

    def read(self):
        with os.fdopen(os.open(self.path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Choose a regular text file on this computer.")
            data = stream.read(self.LIMIT + 1)
            if len(data) > self.LIMIT:
                raise ValueError("This file is too large for the Pad. Choose a text file of 1 MiB or less.")
            return data, info

    def save(self, text):
        if self.newline != "\n":
            text = text.replace("\r\n", "\n").replace("\n", self.newline)
        try:
            data = self.bom + text.encode(self.encoding)
        except UnicodeEncodeError as error:
            raise ValueError(f"This older text file can’t hold “{text[error.start]}”. "
                             "Save a copy to keep every character.") from None
        if len(data) > self.LIMIT:
            raise ValueError("This sheet exceeds 1 MiB. Shorten it or save a copy.")
        if self.info.st_nlink != 1 or self.info.st_uid != os.getuid() or not os.access(self.path, os.W_OK):
            raise ValueError("Can’t safely replace this file. Save a copy in another folder.")
        # Write beside the original so the final rename is atomic, even on a separate volume.
        stream = tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False)
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(data)
                stream.flush()
                if os.fstat(stream.fileno()).st_gid != self.info.st_gid:
                    os.fchown(stream.fileno(), -1, self.info.st_gid)
                os.fchmod(stream.fileno(), self.info.st_mode & 0o777)
                os.fsync(stream.fileno())
                updated = os.fstat(stream.fileno())
            conflict = "The file changed on disk. Save a copy to keep both versions."
            try:
                raw, info = self.read()
            except (FileNotFoundError, ValueError):
                raise ValueError(conflict) from None
            if (raw != self.raw or not os.path.samestat(info, self.info)
                    or info.st_mtime_ns != self.info.st_mtime_ns or info.st_mode != self.info.st_mode
                    or info.st_uid != self.info.st_uid or info.st_gid != self.info.st_gid or info.st_nlink != 1):
                raise ValueError(conflict)
            os.replace(temp, self.path)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        self.raw, self.text, self.info = data, text, updated

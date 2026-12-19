"""Short-lived, typed context for local Bruddy subscribers."""
import unicodedata


LEASE = 1.25
REFRESH = .75
T3_APPS = frozenset({"com.t3tools.t3code", "t3code"})


def plain(value, limit):
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFC", value[:limit*4])
    clean = "".join(" " if ch.isspace() else ch for ch in value
                    if ch.isspace() or not unicodedata.category(ch).startswith("C"))
    return " ".join(clean.split())[:limit]


def context(window, output, metadata):
    if not isinstance(metadata, dict):
        return None
    app = plain(metadata.get("class"), 96)
    content = metadata.get("contentType")
    if not app or content == "game":
        return None
    kind = content if content in ("photo", "video") else (
        "conversation" if app.casefold() in T3_APPS else "window")
    return {"output": output, "window": window, "app": app,
            "title": plain(metadata.get("title"), 192), "kind": kind}


class Awareness:
    def __init__(self, stream):
        self.stream = stream
        self.current = None
        self.expires = 0

    def update(self, data, now):
        if data is None:
            self.clear(now)
        elif data != self.current or now+LEASE-REFRESH >= self.expires:
            self.current, self.expires = data, now+LEASE
            self.stream.emit("window_context", now, expires=self.expires, **data)

    def clear(self, now):
        if self.current is not None:
            self.current, self.expires = None, 0
            self.stream.emit("window_context_clear", now)

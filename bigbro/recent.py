"""A local, on-demand timeline. A record can point to its owner, never authorize a change."""
from collections import deque
from datetime import datetime, timedelta
import re
import time

from actions import Cards
from preferences import PAGES
from recent_data import Records, Row
import words as w

PAGE = 4


def intent(text):
    if text in {"changes", "bro changes", "bro what changed", "what did i change", "what just changed",
                "show me what changed", "recent changes", "what changed recently",
                "what changed on this computer lately", "what changed since the last time i looked"}:
        return "changes.recent", {}
    match = re.fullmatch(r"(what changed|what has changed|what did you change|what did i change|"
                         r"what did i install|what apps (?:did i install|were installed|have i installed)|"
                         r"what settings (?:did i change|changed)|what was updated|show (?:me )?(?:my )?changes)"
                         r"(?: (?:on|to) (?:this|my|the) (?:computer|machine|laptop|pc))?"
                         r"(?: (today|yesterday|recently|lately|in the last three days))?", text)
    if not match:
        return None
    scope = "all"
    if "install" in match[1]:
        scope = "apps" if "apps" in match[1] else "installs"
    elif "settings" in match[1]:
        scope = "settings"
    elif "updated" in match[1]:
        scope = "updates"
    span = match[2] if match[2] in {"today", "yesterday"} else "recent"
    if (scope, span) == ("all", "recent"):
        return "changes.recent", {}
    return "changes.filter", dict(period=span, category=scope)


def stamp(at, now):
    then, current = datetime.fromtimestamp(at), datetime.fromtimestamp(now)
    return then.strftime("%-I:%M %p" if then.date() == current.date() else "%b %-d · %-I:%M %p")


def matches(row, period, category, now):
    if not now - 72 * 3600 <= row.at <= now:
        return False
    if category in {"apps", "installs"} and row.operation != "install":
        return False
    if category == "apps" and row.kind != "apps":
        return False
    if category == "updates" and row.kind != "updates" and row.operation != "update":
        return False
    if category == "settings" and row.kind != "settings":
        return False
    if period == "recent":
        return True
    day = datetime.fromtimestamp(now).date() - timedelta(days=1 if period == "yesterday" else 0)
    return datetime.fromtimestamp(row.at).date() == day


class Recent(Cards):
    label = w.RECENT
    intent = staticmethod(intent)
    shortcuts = {"recent": ("changes.recent", {})}

    def __init__(self, command, preferences):
        super().__init__(command)
        self.preferences = preferences
        self.verified = deque(maxlen=32)
        self.receipt = None
        self.rows = []

    def active(self):
        return None

    def clear(self):
        self.verified.clear()
        self.rows.clear()
        self.receipt = None
        super().clear()

    def remember(self, view):
        # Only a successful readback sets changed. Keep exact values during this open view only.
        area = view["changed"].partition(".")[0]
        # Plans keep their own grouped undo. The settings receipt may belong
        # to a completely different control, even after a successful plan.
        planned = view.get("planChange")
        if planned:
            self.verified.append(Row(time.time(), "settings", planned, w.RECENT_CONFIRMED, area))
            self.receipt = None
            return
        previous = view["previous"]
        if view["changed"] in {"bar.show-battery", "bar.show-usage"} and previous == w.VISIBLE:
            previous = w.RECENT_SHOWN
        self.verified.append(Row(time.time(), "settings", view["title"], w.RECENT_WAS.format(value=previous), area))
        self.receipt = self.preferences.undo

    def plan(self, name, *, period="recent", category="all"):
        if period not in w.RECENT_WHEN or category not in w.RECENT_SCOPE:
            raise ValueError("timeline")
        self.period, self.category = period, category
        self.now = time.time()
        data = Records()
        self.rows = sorted((row for row in data.read(self.now, self.verified)
                            if matches(row, period, category, self.now)), key=lambda row: -row.at)
        self.gaps = " ".join(w.RECENT_GAP[key] for key in sorted(data.gaps)
                             if category == "all" or key == "partial" or key == category
                             or (key in {"packages", "apps"} and category in {"apps", "installs", "updates"}))
        return self.page(0)

    def page(self, start):
        self.start = start
        choices = []
        for row in self.rows[start:start + PAGE]:
            when = stamp(row.at, self.now)
            caption = w.RECENT_ROW.format(when=when, name=row.name)
            icon = {"apps": "apps", "packages": "package", "updates": "restore"}.get(row.kind, "palette")
            choices.append(dict(self.button(caption, row, icon), label=row.name, amount=when))
        if start + PAGE < len(self.rows):
            choices.append(self.button(w.RECENT_MORE, start + PAGE, "clock"))
        if start:
            choices.append(self.button(w.RECENT_FIRST, 0, "left"))
        elif self.period != "recent" or self.category != "all":
            choices.append(dict(id="recent", text=w.RECENT_ALL, icon="clock"))
        if not self.rows and not choices:
            choices.append(dict(id="recent", text=w.RETRY, icon="restore"))
        title = w.RECENT_WHEN[self.period] if self.rows else w.RECENT_NONE
        return dict(eyebrow=w.RECENT_SCOPE[self.category], title=title,
                    spoken=w.RECENT_SAY.format(title=title, name=choices[0]["text"]) if self.rows else title,
                    choices=choices, body=self.gaps if not start else "", command=self.command("changes"))

    def preview(self, item):
        if isinstance(item, int):
            return self.page(item)
        choices = []
        if (self.receipt and self.verified and item is self.verified[-1]
                and self.preferences.undo is self.receipt):
            choices.append(self.preferences.item(w.PUT_BACK, ("undo",), "undo"))
        elif item.page == "deck":
            choices.append(self.preferences.item(w.RECENT_DECKS, ("pick", "deck", "name")))
        elif item.page in w.RECENT_GROUPS:
            label = w.SETTING_OPEN.format(page=w.RECENT_GROUPS[item.page])
            page = "fluid" if item.page == "plasma" else PAGES.get(item.page, item.page)
            choices.append(self.preferences.item(label, ("studio", page), "apps"))
        choices.append(self.button(w.RECENT_BACK, self.start, "left"))
        return dict(eyebrow=datetime.fromtimestamp(item.at).strftime("%b %-d · %-I:%M:%S %p"),
                    title=item.name, body=item.detail, choices=choices, command=self.command("changes"))

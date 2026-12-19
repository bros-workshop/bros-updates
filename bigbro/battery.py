"""On-demand power checks. Keep current, capacity and time from the same pack readings."""
import os
import re
import time

from lingo import stats
from actions import Cards
import devices
import words as w


_HOURS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
_LENGTH = re.compile(r"\b(\d{1,4}(?:\.\d)?|" + "|".join(_HOURS) + r")[ ‑‐-]?(h(?:ou)?rs?|h|minutes?|mins?)\b")


def intent(text):
    if re.search(r"\b(controllers?|game ?pads?|joysticks?|dualsense|dualshock|joy ?cons?|mouse|keyboard|"
                 r"head(?:set|phones?)|earbuds?|phone|speaker|bluetooth|icon|style|indicator|top shelf|bar)\b", text):
        return None
    if text in {"battery", "bro battery", "bro how much battery is left", "how much battery is left",
                "how much battery do i have", "how much juice is left", "how is my battery", "battery status",
                "how much battery do i have left", "how much battery have i got", "check my battery",
                "battery level", "how much charge is left", "when will it be charged", "how long until full",
                "what is my battery at", "how much charge do i have", "how much charge do i have left",
                "battery percentage", "what is my battery level", "is my battery full"}:
        return "battery.read", {}
    if re.search(r"\b(battery|batteries)\b", text) and re.search(
            r"\b(wear|worn|health|healthy|good|bad|shot|capacity|cycles?|ok|okay|replace|replacement)\b", text):
        return "battery.inspect", dict(topic="health", minutes=0)
    if (re.search(r"\b(?:charger|charging|charges|plugged in)\b", text) and re.search(
            r"\b(?:keeping up|keep up|connected|enough|working|drops?|dropping|charging|charges|drain\w*|"
            r"losing|down|slower|weak|watt\w*)\b", text)
            or text in {"am i plugged in", "am i on battery", "is it plugged in", "is the charger plugged in"}):
        return "battery.inspect", dict(topic="charger", minutes=0)
    if re.search(r"\b(?:battery|on a charge|plugging in|unplugged|without (?:a |my |the )?charger)\b", text):
        movie = bool(re.search(r"\b(?:film|movie|video)\b", text))
        length = _LENGTH.search(text)
        if movie or length or re.search(r"\b(?:how long|enough|make it|run out|time left|will .+ last)\b", text):
            minutes = 60 if re.search(r"\ban hour\b", text) else 0
            if length:
                amount = _HOURS.index(length[1]) + 1 if length[1] in _HOURS else float(length[1])
                minutes = round(amount * (60 if length[2].startswith("h") else 1))
            if 0 <= minutes <= 24 * 60:
                return "battery.inspect", dict(topic="movie" if movie else "time", minutes=minutes)
    return None


def source():
    if devices.guarded() and not os.getenv("LINGO_SYSFS"):
        return None, []
    try:
        return stats.on_ac(), stats.batteries()
    except (OSError, ValueError):
        return None, []


def span(minutes):
    h, m = divmod(minutes, 60)
    hours = w.HOURS[h != 1].format(n=h)
    mins = w.MINUTES[m != 1].format(n=m)
    if h and m:
        return w.BATTERY_TIME.format(hours=hours, minutes=mins)
    return hours if h else mins if m else w.BATTERY_MINUTE


def charger(ac, reading):
    if reading.status == "Charging":
        if ac is False:
            return w.BATTERY_DISAGREE, w.BATTERY_PLUG
        return w.BATTERY_GAIN, ""
    if ac is True:
        if reading.status == "Discharging":
            return w.BATTERY_FALL, w.BATTERY_DIRECT
        if reading.status == "Not charging":
            return w.BATTERY_HELD, ""
        if reading.status == "Full":
            return w.BATTERY_FULL, w.BATTERY_CONNECTED
        return w.BATTERY_CONNECTED, ""
    if ac is False:
        return w.BATTERY_UNPLUGGED, w.BATTERY_PLUG
    return w.BATTERY_NO_AC, {"Discharging": w.BATTERY_DRAIN, "Not charging": w.BATTERY_PAUSED,
                             "Full": w.BATTERY_FULL}.get(reading.status, "")


def time_left(reading, topic, minutes):
    if reading.status in {"Charging", "Full", "Not charging"}:
        return w.BATTERY_ON_BATTERY, ""
    if reading.hours is None:
        return (w.BATTERY_NO_RATE if not reading.watts else w.BATTERY_NO_TIME), w.BATTERY_RECHECK
    left = int(reading.hours * 60)
    estimate = w.BATTERY_LEFT.format(span=span(left)) if left else w.BATTERY_DYING
    if not minutes:
        return estimate, w.BATTERY_START if topic == "movie" else ""
    delta = left - minutes
    if abs(delta) < 5:
        return estimate, w.BATTERY_CLOSE
    result = (w.BATTERY_SPARE if delta > 0 else w.BATTERY_SHORT).format(span=span(abs(delta)))
    return result, estimate + " " + (w.BATTERY_START if topic == "movie" else w.BATTERY_RECHECK)


def health(reading):
    if reading.health is None:
        return w.BATTERY_NO_HEALTH, w.BATTERY_NEED_HEALTH
    title = (w.BATTERY_LOST.format(n=100 - reading.health) if reading.health < 100 else w.BATTERY_ORIGINAL)
    return title, w.BATTERY_CAPACITY.format(n=reading.health)


def details(packs, reading, condition):
    rows = []
    if condition and reading.health is not None and all(p["energy_full"] and p["energy_design"] for p in packs):
        rows.append(w.BATTERY_COUNTS.format(full=sum(p["energy_full"] for p in packs) / 1e6,
                                            design=sum(p["energy_design"] for p in packs) / 1e6))
    elif condition and reading.health is not None and len(packs) == 1:
        rows.append(w.BATTERY_MAH.format(full=packs[0]["charge_full"] / 1000,
                                         design=packs[0]["charge_full_design"] / 1000))
    if len(packs) > 1:
        for i, pack in enumerate(packs):
            item = stats.battery_reading([pack])
            n = item.health if condition else item.capacity
            label = w.BATTERY_CONDITION if condition else w.BATTERY_PORTION
            rows.append(w.BATTERY_PACK.format(n=i + 1) + " · " +
                        (label.format(n=n) if n is not None else w.BATTERY_NO_VALUE))
    elif condition and (cycles := packs[0].get("cycles")) is not None:
        rows.append(w.BATTERY_CYCLES[cycles != 1].format(n=cycles))
    return "\n".join(rows)


def answer(ac, packs, topic, minutes):
    reading = stats.battery_reading(packs)
    points = []
    if not packs:
        return dict(title=w.BATTERY_MISSING, body=charger(ac, reading)[0] if ac is not None else "",
                    _why=w.BATTERY_REASON_MISSING)
    condition = topic == "health"
    title, body = charger(ac, reading)
    if condition:
        title, body = health(reading)
    else:
        if reading.capacity is not None:
            points.append(w.BATTERY_PORTION.format(n=reading.capacity))
        if reading.watts is not None:
            label = w.BATTERY_IN if reading.status == "Charging" else w.BATTERY_OUT
            points.append(label.format(watts=reading.watts))
        if topic in {"time", "movie"}:
            title, body = time_left(reading, topic, minutes)
        elif topic == "charge" and not (ac is True and reading.status == "Discharging"):
            title = w.BATTERY_CAP.format(n=reading.capacity) if reading.capacity is not None else w.BATTERY_NO_CAP
            if reading.capacity is not None:
                points = points[1:]
            if reading.status == "Discharging":
                body = time_left(reading, topic, 0)[0]
            else:
                body = " ".join(filter(None, charger(ac, reading)))
        if reading.status == "Charging" and reading.hours is not None and ac is not False:
            full = round(reading.hours * 60)
            eta = w.BATTERY_UNTIL_FULL.format(span=span(full)) if full else w.BATTERY_SOON
            body = " ".join(filter(None, [body, eta]))
        if topic == "charge" and reading.health is not None:
            points.append(w.BATTERY_CONDITION.format(n=reading.health))
    stamp = w.BATTERY_STAMP.format(time=time.strftime("%-I:%M %p"))
    detail = "\n".join(filter(None, [details(packs, reading, condition), " · ".join(points), stamp]))
    why = w.BATTERY_REASON
    if condition:
        why = w.BATTERY_WHY_WEAR if reading.health is not None else w.BATTERY_NEED_HEALTH
    elif title == w.BATTERY_FALL:
        why = w.BATTERY_WHY_POWER
    elif reading.status == "Discharging" and reading.hours is not None:
        why = (w.BATTERY_WHY_TIME.format(energy=reading.watts * reading.hours, watts=reading.watts,
                                         span=span(int(reading.hours * 60)))
               if reading.watts else w.BATTERY_WHY_CHARGE)
        if topic == "movie" and minutes:
            why += " " + w.BATTERY_WHY_MOVIE.format(span=span(minutes))
    elif reading.status == "Charging":
        why = w.BATTERY_WHY_GAIN
    return dict(title=title, body=body, detail=detail, _why=why)


class Battery(Cards):
    label = w.BATTERY
    shortcuts = {}
    intent = staticmethod(intent)

    def active(self):
        return None

    def plan(self, name, topic="charge", minutes=0):
        if topic not in {"charge", "charger", "health", "time", "movie"} or not 0 <= minutes <= 1440:
            raise ValueError("battery")
        ac, packs = source()
        view = answer(ac, packs, topic, minutes)
        choices = [self.button(w.RETRY, (topic, minutes), "restore")]
        if packs and topic == "charge":
            choices.append(self.button(w.BATTERY_CHARGER, ("charger", 0), "bolt"))
            choices.append(self.button(w.BATTERY_HEALTH, ("health", 0), "gauge"))
        elif packs:
            choices.append(self.button(w.BATTERY_NOW, ("charge", 0), "clock"))
        if topic == "charge":
            choices.append(dict(id="power-status", text=w.POWER, icon="bolt"))
        heading = w.BATTERY_HEALTH if topic == "health" else w.BATTERY
        if minutes:
            heading = w.BATTERY_FOR.format(span=span(minutes))
        return dict(view, eyebrow=heading, choices=choices, command=self.command("battery"), ability=name)

    def preview(self, choice):
        topic, minutes = choice
        return self.plan("battery.read" if topic == "charge" else "battery.inspect", topic, minutes)

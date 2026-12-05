"""Shared event names and default switches."""

# Directly observable events; the remaining cues can still be auditioned.
EVENTS = {
    "lock": True, "unlock": True, "login": True, "welcome": True, "power-menu": True,
    "shutdown": True, "reboot": True, "sleep": True, "deck": True,
    "kickflip": False, "window-open": False, "window-close": False,
    "notification": True, "volume-tick": True, "screenshot": True,
    "charger-in": True, "charger-out": True, "low-battery": True,
    "send-level": True, "usb-in": False, "usb-out": False, "denied": True,
    "logout": True, "workspace": False, "update-available": True,
}
OBSERVED = {
    "lock", "unlock", "login", "welcome", "power-menu", "shutdown", "reboot", "sleep",
    "deck", "kickflip", "window-open", "window-close",
    "charger-in", "charger-out", "low-battery", "send-level", "usb-in", "usb-out", "volume-tick", "screenshot", "logout", "workspace", "update-available",
}
# Packs recorded by a person: the shipped WAVs are the source and nothing renders them.
RECORDED_PACKS = {"voice-bro", "voice-neutral", "schwomp"}
PACKS = {
    "glass": "Clean glass chimes, air and a soft sub thump.",
    "arcade": "Rounded 8-bit pulses and bright token blips.",
    "crt": "Tube hum, a degauss knock and a breath of static.",
    "skate": "Board pops, rolling wheels and a short grind.",
    "lofi": "Swung electric piano, warm tape and dusty sevenths.",
    "jazz": "Dry upright bass, brushed snare and a witty vibraphone.",
    "kalimba": "Airy pentatonic tines and small bells.",
    "club": "Dark sub bass, filtered stabs and dry clave.",
    "console": "Evolving pads and glassy bells for a slow reveal.",
    "voice-bro": "Spoken desktop cues with casual Bro phrasing.",
    "voice-neutral": "Spoken desktop cues with plain status announcements.",
    "schwomp": "The mouth sounds pack.",
}

CHIMES = {
    "glass": "Glass",
    "arcade": "Arcade",
    "crt": "CRT",
    "skate": "Skate",
    "lofi": "Lo-Fi",
    "jazz": "Jazz",
    "kalimba": "Kalimba",
    "club": "Club",
    "console": "Console",
    "voice-bro": "Bro Voice",
    "voice-neutral": "Neutral Voice",
    "schwomp": "Schwomp",
    "strings": "String Rise",
    "ident": "Three-Note Ident",
}
WELCOME_CHIMES = {
    **CHIMES,
    "jazz-entrance": "The Entrance",
    "jazz-curtain-up": "Curtain Up",
}
MEDLEY = ("login", "notification", "lock", "charger-in")

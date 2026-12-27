"""Big Bro's on-screen language. Keep observations separate from causes and promises."""
from lingo.env import products

UI = {
    "name": products.NAMES["investigator"], "live": "Live", "paused": "Paused", "close": "Close",
    "fold": "Fold the instrument", "expand": "Open the instrument", "back": "Overview",
    "ask": "Ask about your computer…", "submit": "Ask", "help": "What can you do?",
    "cpu": "CPU", "gpu": "GPU", "memory": "Memory", "storage": "Storage", "temp": "CPU temp",
    "network": "Network", "noSensor": "No sensor", "noGPU": "No reading", "asleep": "Asleep",
    "offline": "Not connected", "pending": "Measuring…", "free": "free", "used": "used", "of": "of",
    "tasks": "Processes", "perCore": "CPU per core", "rss": "Memory", "time": "Time",
    "sortCPU": "Sort processes by CPU use", "sortMemory": "Sort processes by memory use",
    "chart": "Live usage. Use the arrow keys to choose a reading and Enter to inspect it.",
    "select": "Pick a point to investigate", "now": "Now", "seconds": "s", "history": "No history before I opened.",
    "options": "What should I check?", "copy": "Copy", "copied": "Copied", "cancel": "Cancel",
    "working": "Checking…", "unavailable": "I lost the readings. Close me and try again.",
    "command": "Show command", "esc": "Esc", "error": "I couldn’t confirm that.",
    "micLevel": "Input level", "micLeft": "%1 s left", "micStarting": "Connecting…",
    "micQuiet": "Quiet", "micHigh": "Loud",
    "couchReady": "Say the word.", "couchNo": "Not now", "padHold": "Hold",
}
CHOICES = {
    "desk": ("Remember this desk setup", "monitor"),
    "backup": ("Back up a folder", "usb"),
    "load": ("What’s using the CPU?", "gauge"),
    "sound": ("Where’s my sound going?", "wave-sine"),
    "space": ("How much space is free?", "drive"),
    "heat": ("How hot is the CPU?", "flame"),
    "disks": ("Disks and partitions", "drive"),
    "folders": ("What’s filling my disk?", "drive"),
    "screenshots": ("Screenshots", "photo"),
    "slow": ("Why is it slow?", "gauge"),
    "loud": ("Why is it loud?", "flame"),
    "memory": ("What’s using memory?", "layers-subtract"),
    "stop": ("Stop checking", "close"),
    "again": ("Check again", "restore"),
    "readings": ("Recent readings", "clock"),
}
UNKNOWN = "I can’t answer that one. Here’s what I can check."
NO_EARLIER = "I don’t have readings from before I opened. Pick a point on the graph to see what I caught."
MISSING = "That reading is no longer in view. Pick another point on the graph."
NO_COMMAND = "I don’t know a bro command for that exact view."
WAIT = "I need two readings to measure CPU use. Give me a second."
SOURCE = "System readings"
HELPER_NAMES = {
    "pw-cat": "Sound Runner", "pw-play": "Sound Runner", "pw-record": "Sound Runner",
    "pw-dump": "Volume Assistants", "pactl": "Volume Assistants", "wpctl": "Volume Assistants",
    "dbus-broker": "Switchboard Operator", "dbus-daemon": "Switchboard Operator",
    "systemd": "System Manager", "Xwayland": "Older App Translator",
}
HELPERS = "Other background tasks"
SYSTEM_TASKS = "System tasks"
PYTHON_TASKS = "Python tasks"
PLURAL_TASKS = {HELPERS, SYSTEM_TASKS, PYTHON_TASKS, "Volume Assistants", "Sound Crew", "BrOS Window Painters"}
SERVICE = "Background service"
REAPER = "A music studio for recording, editing and mixing audio."
UNKNOWN_PROCESS = "I don’t have a description for this process. Its system name and number are below."
UNKNOWN_GROUP = "I don’t have descriptions for these tasks. Their system names and numbers are below."
PROCESS_PICK = "Pick a row under Processes to see what it does."
PROCESS_MISSING = "I don’t see that process in this reading."
PROCESS_CHOICE = "{name}  ·  PID {pid}"
PROCESS_WHICH = "Which process do you mean?"
PROCESS_PART = "Part of {name}  ·  {stamp}"
GROUP_BUSY = "These {count} processes used {cpu:g}% of one core."
PROCESS_MOST_MEMORY = "Most memory  ·  {stamp}"
PROCESS_MOST_CPU = "Most CPU  ·  {stamp}"
MY_READING = "I’ll have my own reading in a moment."
SNAPSHOT = "At {stamp}"
HISTORY = "I wasn’t measuring then."
READINGS = "Recent readings"
READINGS_PEAK = "The highest CPU reading was {cpu}%."
READINGS_COMPARE = "Compare with now"
READINGS_WHEN = "When did I plug in?"
READINGS_BUSY = "What was busy?"
READINGS_AGAIN = "Read the CPU now"
READINGS_CURRENT = "CPU is at {cpu}% now."
READINGS_SINCE = "My first reading was at {stamp}."
READINGS_BEFORE = "The last reading before you opened me was at {stamp}."
READINGS_WAIT = "I need a second reading to compare. Check again in a moment."
READINGS_NEAREST = "At {stamp}, CPU was at {cpu}%."
READINGS_APP = "{app} was using the most CPU."
READINGS_NO_APP = "I couldn’t identify a leading app then."
READINGS_POWER = "External power came on between {start} and {end}."
READINGS_UNPLUG = "External power went off between {start} and {end}."
READINGS_NO_PLUG = "I didn’t catch the charger connecting."
READINGS_NO_UNPLUG = "I didn’t catch the charger disconnecting."
READINGS_CHANGE = "At {start} BrOS was on battery. At {end} it was plugged in."
READINGS_REMOVED = "At {start} BrOS was plugged in. At {end} it was on battery."
READINGS_UNKNOWN = "I don’t have a power reading for that time."
READINGS_GAP = "There’s a gap between readings."
READINGS_GAP_HERE = "That falls in a gap. I wasn’t taking readings then."
READINGS_NO_CPU = "I don’t have a CPU reading for that moment."
READINGS_CPU = "CPU {n}%"
READINGS_RAM = "Memory {n}%"
READINGS_AC = "Plugged in"
READINGS_DC = "On battery"
READINGS_REASON = "I compared {n} CPU readings from the last 15 minutes. The highest was at {stamp}."
READINGS_REASON_ONE = "I have one CPU reading, taken at {stamp}."
READINGS_INTERVAL = "I keep a reading every 15 seconds while I’m open, plus a reading when power changes."
READINGS_WINDOW = "I keep at most 15 minutes of readings, only while I’m open."
READINGS_YESTERDAY = "I don’t have readings from yesterday."
BATTERY_YESTERDAY = "I don’t have yesterday’s battery readings."
BATTERY_REASON = "I use the charge and power readings the battery reports now."
BATTERY_REASON_MISSING = "BrOS has no reading from a system battery. I leave out batteries in accessories."
BATTERY_WHY_TIME = "The battery reports {energy:.1f} Wh left. At {watts:.1f} W that gives {span}."
BATTERY_WHY_MOVIE = "I set aside {span} for the movie."
BATTERY_WHY_CHARGE = "I divided the charge left by the current leaving the battery."
BATTERY_WHY_WEAR = "I compared what a full charge holds now with what the battery was designed to hold."
BATTERY_WHY_POWER = "BrOS sees the charger, and the battery reports that it’s still discharging."
BATTERY_WHY_GAIN = "The battery reports that it’s taking in power. I need it to discharge before I can estimate time left."
BATTERY_WHY_YESTERDAY = "I check charge, drain and capacity when you ask. I only keep short readings of CPU, memory and the power connection."
PROCESS = "PID {pid}  ·  {stamp}"
GROUP = "{count} processes  ·  {stamp}"
MEMBER = "{raw}  ·  PID {pid}"
CPU = "The CPU was at {cpu}%."
BUSY = "{name} used {cpu:g}% of one core."
TOP = "{name} used the most CPU at {cpu}% of one core."
QUIET = "No app stood out in that interval."
MEMORY = "It held {size} of memory."
GROUP_MEMORY = "They held {size} of memory."
NO_PROCESS_RATE = "Pick a later reading to see CPU use."
NO_TEMPERATURE = "I can’t read a CPU temperature sensor here."
TEMPERATURE = "The hottest CPU sensor read {value} °C."
FREE = "{free} free"
DISK = "{used} used out of {total} on the drive with your Home folder."
NO_DISK = "I couldn’t read the space on your Home drive."
RESERVED = "The filesystem keeps {size} aside."
HOME_DISK = "Storage  ·  Home drive"
HOME = "Home"
COUNTING = "Counting…  {count:,} files"
COUNTED = "{count:,} files counted"
SKIPPED = "  ·  {count:,} skipped"
USED_LABEL = "{size} used"
OUTSIDE = "Outside Home"
SYSTEM = "Apps and system"
PACKAGES = "Package downloads"
RESTORE = "Restore points"
SHARED = "Shared blocks"
PERMISSION = "Needs permission"
AT_LEAST = "At least {size}"
ELSEWHERE = "Off this drive"
COUNTING_MORE = "Counting…"
OTHER = "Other"
REMAINING = "Still to account for"
OVERLAP = "Net difference"
SHARED_NOTE = "Shared blocks can count twice"
RESTORE_UNKNOWN = "Size unavailable"
FOLDER_BACK = "Back"
SET_ASIDE = "Set aside"
LOOSE = "Files here"
LOOSE_MORE = "Files here and other folders"
LEADER = "{name} at {size}"
LEAD = " and "
DISK_NAMES = {
    ".": HOME, ".local": "App data", ".cache": "App caches", ".config": "App settings",
    ".var": "Flatpak data", ".var/app": "Flatpak apps", ".steam": "Steam games",
    ".local/share": "Apps and games", ".local/state": "App history", ".local/bin": "Local tools",
    ".local/share/Steam": "Steam games", ".local/share/Steam/steamapps": "Game library",
    ".local/share/Steam/steamapps/common": "Installed games", ".local/share/Trash": "Trash",
    ".local/share/flatpak": "Flatpak apps", ".local/share/bros-models": "Downloaded models",
    ".cache/huggingface": "Downloaded models", ".ollama": "Ollama models",
    ".local/share/lutris": "Lutris games", ".local/share/heroic": "Heroic games",
    ".t3": "T3 Code", ".codex": "Codex", ".mozilla": "Firefox", ".wine": "Windows apps",
}
OPEN_FILES = "Open in Files"
NO_SIZES = "I found no files to measure here."
SIZE_FAILED = "I couldn’t measure these folders."
SEE_FILES = "Open Home in Files to check the folders on this drive."
NO_DELETE = "Choose files to remove in Files."
FOLDER_SENT = "I asked Files to open {name}."
FOLDER_FAILED = "I couldn’t confirm that. Check the folder in Files."
SHOTS = "Screenshots"
SHOTS_DEFAULT = "Screenshots · Standard shortcuts"
SHOT_COMMAND = "bro where did my screenshot go"
SHOT_LATEST = "Last saved · {when}"
SHOT_DATE = "{day} at {when}"
SHOT_TIP = "{key} copies. Use Ctrl+V to paste."
SHOT_COPY = "{key} copies a selection. Paste it with Ctrl+V."
SHOT_AREA = "{key} saves a selection in {path}."
SHOT_FULL = "{key} saves the whole screen in {path}."
SHOT_EDITOR = "{key} opens the editor. Save puts the picture in {path}."
SHOT_CLIP = "{key} copies the whole screen. Paste it with Ctrl+V."
SHOT_CUSTOM = "Check the destination for {key} in Top Shelf’s screenshot settings."
SHOT_UNKNOWN = "Check Top Shelf’s screenshot settings for where {key} saves the whole screen."
SHOT_NO_KEY = "There’s no screenshot key for that. Choose one in Shortcuts."
SHOT_WHERE = "Save locations"
SHOT_OPEN = "Open {name}"
SHOT_VIEW = "Open"
SHOT_SELECT = "Show in folder"
SHOT_ASK = "Open this folder?"
SHOT_VERBS = {"folder": OPEN_FILES, "open": SHOT_VIEW, "copy": UI["copy"], "reveal": SHOT_SELECT}
SHOT_QUESTIONS = {"open": "Open this picture?", "reveal": "Show this picture in Files?",
                  "copy": "Replace the clipboard with this picture?"}
SHOT_UNREADABLE = "I couldn’t preview the latest picture."
SHOT_GONE = "I can’t find that picture here anymore."
SHOT_SHOWN = "I asked Files to show the picture."
SHOT_OPENED = "I asked your picture viewer to open it."
SHOT_COPIED = "The picture is on your clipboard."
SHOT_PASTE = "Press Ctrl+V to paste it."
WINDOWS = "Find a window"
WINDOW_COMMAND = "bro find my windows"
WINDOW_BROWSER_COMMAND = "bro where did my browser window go"
WINDOW_PICK = "Which window?"
WINDOW_COUNT = "{count} windows are open."
WINDOW_ON = "{app} is on {where}."
WINDOW_HERE = "{app} is on this workspace."
WINDOW_AWAY = "{app} is off the screen."
WINDOW_HIDDEN = "{app} is tucked away."
WINDOW_MINIMIZED = "{app} is minimized."
WINDOW_DESK = "workspace {number}"
WINDOW_NAMED = "the {name} workspace"
WINDOW_LAPTOP = "built-in screen"
WINDOW_DISPLAY = "screen {number}"
WINDOW_LOCATION = "{desk} · {screen}"
WINDOW_PARKED = "Tucked away"
WINDOW_OFFSCREEN = "Off screen"
WINDOW_MIN = "Minimized"
WINDOW_NEAR = "Here"
WINDOW_ROW = "{name}  ·  {where}"
WINDOW_DUPLICATE = "{number}. {name}"
WINDOW_GO = "Go to {app}"
WINDOW_SHOW = "Show {app}"
WINDOW_GET = "Bring {app} here"
WINDOW_RESTORE = "Restore {app}"
WINDOW_MOVE = "Only this window will move."
WINDOW_OTHER = "Show all windows"
WINDOW_NONE = "I don’t see that window."
WINDOW_EMPTY = "I don’t see any open windows."
WINDOW_CHECK = "Find a window by app name, or press Alt+Tab to see the pictures."
WINDOW_MISSING = "I can’t see the open windows here."
WINDOW_CHANGED = "That window or its screen changed."
WINDOW_SWITCH = "Press Super+Tab to pick a window."
WINDOW_RETRY = "Check the windows again"
WINDOW_QUESTION = "{action}?"
WINDOW_TABS = "Those windows move together. Press Alt+Tab to pick a tab."
WINDOW_MATCH = "Pick the one you want. The most recently used window is first."
LARGEST = "{name} leads at {size}."
FOLDER_ROW = "{name}  ·  {size}"
DRIVE_USAGE = "{percent}% used"

# Performance and cooling
FAN = "The fastest fan is at {value:,} rpm."
NO_FAN = "I can’t read fan speed here."
NO_STALL = "I didn’t catch a slowdown."
CHECK_CPU = "Here’s the CPU load."
MEMORY_TIGHT = "Memory is running low."
MEM_AVAILABLE = "{value} of memory is available."
MOST_MEMORY = "{app} held the most memory at {size}."
CPU_SHARE = "{load:.0f}% of one CPU core"
CPU_CORES = "about {count:.1f} CPU cores"
ACTIVE_APP = "{name} has been using {unit} since at least {stamp}."
ACTIVE_GROUP = "{name} have been using {unit} since at least {stamp}."
WAIT_IO = "Apps are waiting on the disk."
WAIT_CPU = "Apps are waiting for CPU time."
CPU_HIGH = "The CPU is busy."
GPU_HIGH = "The GPU averaged {value}%."
STALL = "Wait time averaged {value}% over 10 seconds."
CPU_WINDOW = "CPU averaged {value}% across {count} readings."
CPU_ONCE = "CPU was at {value}%."
PEAK = "{name} reached {cpu}% of one core."
LAST_CPU = "Your last check showed {value}% CPU."
LAST_FAN = "The last reading was {value:,} rpm."
REPEAT_LOAD = "Pick a peak on the graph or check again during the slowdown."
PAUSE_LOAD = "Pause a busy app for 10 seconds, then check again."
PAUSE_GPU = "Lower the game’s frame limit and check again."
PAUSE_IO = "Pause a file transfer and check again."
PAUSE_MEMORY = "Save your work and close an unused app, then check again."
PAUSE_APP = "Pause {name} and check again in a minute."
PAUSE_HEAT = "Pause a game or video for a minute, then check again."
SEE_APP = "Inspect {name}"
MEMORY_USED = "{used} of {total} in use."
NO_MEMORY = "I couldn’t read memory use."
HELP = "Here’s what I can check."
TEACH = "Here’s the command."
CHECK = "Pick a reading"
LEAVE = "All right."
PRESS_ENTER = "Press Enter or click “{confirm}” to approve this."
WELCOME = "Anytime."
NO_EARS = "I can’t hear you."
NO_EARS_BODY = "Until the full speech kit is here, I only read what you type."
KIT = "Speech kit"
KIT_OPEN = "Get the full speech kit"
KIT_NONE = "I listen with the full speech kit, and this PC doesn’t have it yet. It’s a {size} download, once. Speak Easy types better with it too."
KIT_GET = "Get it"
KIT_GO_ON = "Keep going"
KIT_AGAIN = "Try again"
KIT_PART = "{done} of {total}"
KIT_GETTING = "Getting the speech kit"
KIT_PAUSED = "The speech kit is partway here."
KIT_STOPPED = "The speech kit stopped."
KIT_READY = "I can hear you now."
KIT_READY_BODY = "Hold Super+B and talk."
MIC_OFF = "Microphone is off. Click the microphone on Top Shelf to turn it on."
WAITING = "I’m listening for “{phrase}”."
WAITING_BODY = ("The phrase is matched on this computer, and words close to it can wake me too. A dot shows on the "
                "Top Shelf microphone while I’m listening for it. I stop while the screen is locked.")
ON_REQUEST = "I listen when you ask, not before."
ON_REQUEST_BODY = ("The microphone opens when you hold Super+B, tap it, or click the microphone in my window. After a tap "
                   "or a click I keep listening for a follow-up until eight quiet seconds pass. “Mic on” shows in my "
                   "window while I’m listening.")
HEARD_HERE = "Your speech is turned into words on this computer. No audio is saved."
# True while a T3 message is the only thing Big Bro can send. docs/PRIVACY.md says the same: change them together.
LEAVES_NOTHING = "Nothing you say or type to me leaves this computer."
LEAVES_T3 = "The only words that leave this computer are a T3 message you approve."
STOP_WAITING = "Stop listening for “{phrase}”"
NOT_HERE = "I can’t do that from here."
IN_TERMINAL = "Type this in a terminal. Super+Return opens one."
WHO = "I’m {name}."
WHO_BODY = "I keep an eye on this computer. Ask me why it’s slow, where your sound is going or what’s filling the disk."
ONE_AT_A_TIME = "Which should I do first?"
WHICH_RETURN = "Which should I put back?"
RETURN_APP = "{app}’s sound"
WHICH_ONE = "Which one did you mean?"
PREVIEW = "Preview"
CURRENT_VALUE = "The current choice is {value}."
PREVIOUS_RESTORED = "I put {value} back."
ROLLBACK_UNCERTAIN = "I couldn’t verify the return. Check the current choice in {owner}."
SOUND_RESTORED = "I put {app} back on {label}."
WHICH_OUTPUT = "Which output should {app} use?"
SOUND_LEVEL = "Volume for {label} is {level}%."
SOUND_MUTED = "Sound from {label} is muted."
SOUND_PREVIEW = "{app} would play on {label}."
DESK_TITLE = "Desk setup"
DESK_COMMAND = "bro remember this desk setup"
DESK_CONNECT = "Connect the screen at your desk."
DESK_WHERE = "Arrange your workspaces, choose your speakers, then check again."
DESK_OFFLINE = "I can’t follow display changes here."
DESK_REOPEN = "Check that Send is running on this desktop, then try again."
DESK_CHANGED = "The desk setup needs another look."
DESK_REFRESH = "Check the connected screens and speakers, then pick what to remember."
DESK_EMPTY = "I need a numbered workspace or a speaker."
DESK_PICK = "What should I remember?"
DESK_SINGLE = "Pick what to bring back each time {screen} connects."
DESK_SEVERAL = "Pick what to bring back each time these screens connect together."
DESK_SAME_PORT = "I’ll recognize it by this port."
DESK_PORTS = "I tell these screens apart by their ports. Keep each in the same port."
DESK_REPLACE = "Your picks will replace the saved setup."
DESK_PORT = "{port} · {label}"
DESK_SPACE = "Workspace {number}"
DESK_BUILTIN = "Built-in screen"
DESK_SOUND = "Sound"
DESK_SAVE = "Save for next time"
DESK_REVIEW = "Review picks"
DESK_SAVED = "I’ll remember this desk."
DESK_PAUSED = "Desk setup is off."
DESK_RETURN = "When you unplug, I’ll put back the parts you haven’t changed."
DESK_OFF = "Next time you dock, the usual desktop rules apply."
DESK_DISABLE = "Turn off"
DESK_ENABLE = "Use next time"
DESK_FORGET = "Forget this setup"
DESK_EDIT = "Choose again"
DESK_MISSING = "Not connected"
DESK_CLOSED = "Closed · {screen}"
DESK_NONE = "I don’t have a setup saved for this desk."
DESK_UNDO = "Go back to the desk setup you had before this change."
DESK_REMOVED = "I removed the saved setup."
DESK_RESTORED = "Your earlier desk setup is back."
RETRY = "Check again"

# Mixer levels
LEVEL_KIND = {"app": "App volume", "output": "Speakers and headphones", "input": "Microphone"}
LEVEL_MISSING = {"input": "I don’t see a microphone.", "output": "I don’t see a sound output."}
LEVEL_CONNECT = "Connect one and check again."
LEVEL_MIXED = "These levels don’t move together."
LEVEL_CHECK = "Check the individual levels in Mixer."
LEVEL_RANGE = "Pick a volume from 0% to 150%."
LEVEL_VALUE = "{level}%"
LEVEL_MUTED = "Muted at {level}%"
LEVEL_KEPT_MUTE = "Volume for {label} is {level}%. It’s still muted."
LEVEL_MUTE = "Mute"
LEVEL_UNMUTE = "Unmute"
LEVEL_TO = "Set to {level}%"
LEVEL_CONFIRM = "Change it"
LEVEL_PICK = "Which one?"
LEVEL_NONE = "I don’t have an earlier sound level to restore."
LEVEL_EXCLUDE = "Pick one app to adjust on its own."
LEVEL_RETURN = "{label} volume"
LEVEL_ASK = "Change {label}?"
LEVEL_LINK = "{app}  ·  {label}"
LEVEL_DETACHED = "No output connected"
LEVEL_SILENT = "  ·  Silent"
LEVEL_LISTENERS = "These apps have a microphone connection."
LEVEL_NO_INPUTS = "I don’t see an app connected to a microphone."
LEVEL_OUTPUTS = "Here’s where each app is playing."
LEVEL_APP = "This controls the sound from this app."
LEVEL_SCOPE = {
    "app": "This applies to all sound from this app until you adjust it or choose Put back.",
    "output": "This affects every app playing here until you adjust it or choose Put back.",
    "input": "This stays in effect for every app using this microphone until you adjust it or choose Put back.",
}
LEVEL_LIVE = "Apps connected to this microphone can hear it. That includes {apps}. You can mute it again in Mixer."
LEVEL_INPUT_ACTIVE = "An app is connected to this microphone. You can mute it again in Mixer."
LEVEL_BOOST = "Above 100%, the sound can distort."
LEVEL_RESTORED = "I put {label} back to {value}."

# Every app that follows the default output
OUTPUT_ALL = "All sound"
OUTPUT_ASK = "Play all sound on {label}?"
OUTPUT_SCOPE = "It stays there until you pick another output or put it back."
OUTPUT_DONE = "Sound plays on {label}."
OUTPUT_ALREADY = "Sound already plays on {label}."
OUTPUT_MISSING = "I don’t see that sound output."
OUTPUT_CONNECT = "Plug it in or switch it on, then ask again. For now, sound plays on {label}."
OUTPUT_MUTED = "{label} is muted. Say “unmute the sound” to hear it."
OUTPUT_ZERO = "The volume is at 0%. Say “turn the volume up” to hear it."
OUTPUT_OWN = "These apps keep the output you gave them."

# “Stop using my Backpack”. The Backpack screen asks once more with the drive’s name, so this card only opens it.
BACKPACK_STOP = "I can stop offering to back up."
BACKPACK_STOP_BODY = "Your backups stay on the drive. You can use it again whenever you like."
BACKPACK_STOP_GO = "Stop using it"

# Which microphone he and every app hear
MIC_SWITCH = "Microphone"
MIC_USING = "I’m listening through the {label}."
MIC_USING_MUTED = "The mic I’m using is off. It’s the {label}."
MIC_EVERYONE = "Every app uses the same one."
MIC_UNSURE = "The headphone jack can’t tell if what’s plugged in has a mic. If it does, pick it here."
MIC_USE = "Use the {label}"
MIC_USE_ASK = "Switch to the {label}?"
MIC_OPENS = "That mic is on, so any app that’s listening will hear you."
MIC_MISSING = "I don’t see that microphone."
MIC_CONNECT = "Connect it, then ask again. For now I’m listening through the {label}."
MIC_NO_BACK = "I haven’t switched microphones."
MIC_JACK_EMPTY = "I don’t see anything in the headphone jack."
MIC_JACK_PLUG = "Plug them in, then tell me again."

# Microphone meter
MIC_LEVEL = "Microphone level"
MIC_ASK = "Test {label}?"
MIC_SCOPE = "Watch the level for {seconds} seconds. Choose Stop test to finish early. No audio is saved or played back."
MIC_MUTED = "The microphone is muted on {label}."
MIC_START = "Test microphone"
MIC_STOP = "Stop test"
MIC_SPEAK = "Say a few words."
MIC_TIMER = "The meter stops after {seconds} seconds. No audio is saved or played back."
MIC_STOPPED = "The meter stopped."
MIC_CHANGED = "The microphone changed."
MIC_RESULTS = {
    "signal": ("Sound reached BrOS.", "For a call, pick this microphone in the app."),
    "hot": ("The level hit the limit.", "Lower the microphone level or move a little farther away, then try again."),
    "quiet": ("I didn’t see the level move.", "Check the switch on the microphone and try again."),
    "changed": (MIC_CHANGED, "Check the selected input before you test again."),
    "unavailable": ("I couldn’t confirm that.", "Check the microphone connection and try again."),
    "stopped": (MIC_STOPPED, ""),
}

# Playback
PLAYBACK = "Mixer  ·  Playback"
REVIEW = "Review this change"
VERIFIED = "Done"
WHICH_APP = "Which app should I check?"
WHICH_APP_MOVE = "Which app’s sound should I move?"
WHICH_BACK = "Which app should I put back?"
APP_OUTPUT = "{app}  ·  {output}"
ROUTE = "{source} → {target}"
DEFAULT = "The default output is {label}."
PLAYING = "{app} plays on {label}."
FOLLOWS = "It follows the default output."
PINNED = "It uses its own saved output."
TRY_OUTPUT = "Try another output for 20 minutes"
NO_AUDIO = "I couldn’t reach Mixer."
AUDIO_SERVICE = "Check that sound is working, then try again."
NO_ROUTE = "I can’t isolate that playback."
UNCLEAR = "Check the app’s output in Mixer, then try again."
SILENT = "I don’t see any apps playing."
START_SOUND = "Start playback in the app, then check again."
NOT_FOUND = "I couldn’t match that app or output."
NO_MOVE = "I don’t see a temporary move I can put back."
CONNECT = "Connect another output to try a move."
BAD_DURATION = "How long? Try 20 minutes or an hour."
HOURS = ("1 hour", "{n} hours")
MINUTES = ("1 minute", "{n} minutes")
SECONDS = ("1 second", "{n} seconds")
MOVE = "Move {app} for {length}?"
SCOPE = "All of {app}'s sound moves. Other apps and your mic stay put."
RETURN_DEFAULT = "It goes back by itself after {length}, or sooner if you choose Put back."
RETURN_PIN = "It goes back to {label} after {length}, or sooner if you choose Put back. If that output is disconnected, it follows the default."
MOVE_SOUND = "Move sound"
MOVED = "It goes back at {end}, or sooner if you like."
UNTIL = "The temporary move ends at {end}."
PUT_BACK = "Put back"
BACK = "Put {app} back now?"
END_MOVE = "This ends the timer now and restores all {app} playback and its saved output."
FOLLOWS_AGAIN = "It’ll follow the default until you choose another output. You can always move it again."
PIN_AGAIN = "It’ll stay on that output until you choose another. You can always move it again."
RESTORED = "{app} is back on {label}."
EXPIRED = "That approval card expired."
DEFER = "I set that change aside."
CHANGED = "The sound setup changed."
REVIEW_AGAIN = "I left the sound alone. Check the route again before moving it."
CHECK_SOUND = "Check where the app plays now. You can end a temporary move in Mixer."

# Settings. Questions, approvals, receipts and safe handoffs share this vocabulary.
UI["settings"] = "Settings"
ON, OFF = "On", "Off"
VISIBLE, HIDDEN = "Visible", "Hidden"
FOLLOW_DEFAULT = "Automatic"
NOTICE_TIME = "{scale}%  ·  {info:g} sec"
NOTICE_EXAMPLE = "Info notices stay for {info:g} seconds. Alerts stay for {alert:g} seconds."
SETTINGS = "What would you like to check or change?"
PREFERENCES = "Settings"
SETTINGS_MENU = (
    ("bigbro.voice", "Speak while I wait", "wave-sine"),
    ("notices.duration", "Make notices easier to catch", "clock"),
    ("notices.position", "Move notices to a corner", "bell"),
    ("bar.show-battery", "Show or hide the battery", "layout-navbar"),
    ("bar.meter-style", "Change how meters look", "gauge"),
    ("bar.app-icon-style", "Change app icon colors", "palette"),
    ("copies.check-every-file", "Check every file", "usb"),
)
LOOKS = "Pointer, text and appearance"
LOOKS_MENU = (
    ("cursor.size", "Resize the pointer", "cursor"),
    ("style.font-ui-size", "Resize interface text", "apps"),
    ("style.font-mono-size", "Resize terminal text", "terminal"),
    ("deck.name", "Use a different Deck", "palette"),
    ("windows.opacity-active", "Make windows easier to read", "layout-navbar"),
)
FONT_SAMPLE = "Aa"
MONO_SAMPLE = "1l0O"
PIXELS = "{value} px"
OPACITY = "{value:g}% opaque"
SETTING_NAMES = {
    "mouse.effect": "Mouse effect",
    "cursor.size": "Pointer size", "deck.name": "Deck",
    "style.font-ui-size": "Interface text size", "style.font-mono-size": "Monospace text size",
    "style.color-scheme": "App appearance", "windows.opacity-active": "Active window opacity",
    "windows.opacity-inactive": "Background window opacity", "windows.rounding": "Window corners",
    "windows.blur": "Window blur", "windows.border": "Window border width",
    "notices.duration": "Notice duration", "notices.position": "Notice position",
    "notices.enabled": "Notice style", "bar.show-battery": "Battery indicator",
    "bar.show-usage": "Claude and Codex usage",
    "bar.meter-style": "Meter style", "bar.values": "Meter numbers",
    "bar.sparklines": "Meter history", "bar.app-icon-style": "App icon colors",
    "bar.pause-fullscreen": "Pause meters in fullscreen", "bar.power-button": "Power button",
    "bar.prism-motion": "Notification motion", "bar.bar-height": "Bar height",
}
WAKE_TITLE = "Listen for “{phrase}”"
SETTING_EFFECT = {
    "bigbro.t3-aloud": "Anyone nearby can hear new replies. Press Esc to stop Big Bro.",
    "bigbro.hey-bro": "The microphone listens locally for your wake phrase while the dot is visible.",
    "bigbro.voice": "Quick answers stay quiet. Type to interrupt Big Bro.",
    "bigbro.do-it": "A clear request starts as soon as you say it. “Put it back” undoes it.",
    "cursor.size": "The pointer changes on every display. Some apps pick it up when they reopen.",
    "style.font-ui-size": "Apps that follow the system font use this size.",
    "style.font-mono-size": "This changes the terminal and other apps that use the system monospace font.",
    "style.color-scheme": "Apps that follow the system appearance use this color scheme.",
    "deck.name": "This switches the desktop colors, wallpaper and effects.",
    "windows.opacity-active": "Only the active window changes.",
    "windows.blur": "This changes the blur behind windows.",
    "bar.island": "This covers Top Shelf’s pop-ups for volume, brightness, media and other active events. Ordinary notices still appear.",
    "bar.show-battery": "Only the battery indicator changes.",
    "bar.show-usage": "Top Shelf shows how much of this week’s allowance is left.",
    "copies.check-every-file": "This applies to future backups, Backpack and Move In.",
    "privacy.forget": "On, your clipboard history starts empty after you restart or sign in. Anything you pinned stays.",
    "bar.pause-fullscreen": "This controls meter refreshes while an app fills the screen.",
    "bar.meter-style": "This changes the meters on Top Shelf.",
    "bar.app-icon-style": "This affects icons on Top Shelf and in the island.",
    "notices.enabled": "This changes how BrOS shows system notices.",
    "notices.position": "New BrOS notices will appear in this corner.",
    "bar.prism-motion": "This applies to Prism notifications. Reduced motion also limits these effects.",
    "bar.sparklines": "This changes the short history lines under the meters on Top Shelf.",
    "bar.values": "This changes the numbers next to the meters on Top Shelf.",
    "bar.battery-skin": "Only the look of the battery indicator changes.",
}
SETTING_NOW = "Now  ·  {value}"
SETTING_DECK_ONLY = "This applies to {deck} only."
SETTING_ALL_DECKS = "This applies across Decks."
SETTING_PREVIOUS = "It stays until you change it. Put back restores {old}."
SETTING_INHERITED = "It stays until you change it. Put back clears this override."
SETTING_FOLLOW = "This follows the earlier setting until you change it again."
SETTING_FOLLOW_RESET = "This clears the override until you set it again. Put back restores {old}."
SETTING_LIMIT_MET = "You’re at the limit for this computer."
SETTING_PROMPT = "Which would you like?"
SETTING_OTHER = "Choose another"
SETTING_MORE = "More choices"
SETTING_TITLE = "Change {title}?"
SETTING_BACK = "Put {title} back?"
SETTING_REPLACE = "This replaces the last choice. Put back restores {old}."
SETTING_SCOPE = "This stays until you change it. Choose Put back to restore {old}."
SETTING_INHERIT = "This stays until you change it. Choose Put back to follow your Deck again."
SETTING_DEFAULT = "This stays until you change it. Choose Put back to use the default again."
SETTING_RESTORE = "This restores the earlier choice. You can change it again in Settings."
SETTING_RESTORE_DEFAULT = "Your Deck will set this again. You can change it in Settings."
SETTING_RESTORE_NOTICE = "New notices use the default again. You can change it in Settings."
SETTING_RESET = "This follows your Deck until you choose a value. Put back restores {old}."
SETTING_RESET_NOTICE = "This uses the default until you choose a value. Put back restores {old}."
SETTING_APPLY = "Save change"
SETTING_DONE = "{title}  ·  {value}"
SETTING_SPOKEN = "{title} is now {value}."
SETTING_REVIEW_SPOKEN = "Change {title} from {source} to {target}?"
SETTING_SAME = "That’s already the current choice."
SETTING_DONE_TEXT = "It stays until you change it."
SETTING_NOT_SET = "You’re already using the inherited choice."
SETTING_PUT_BACK = "The earlier choice is back."
SETTING_STALE = "That setting changed."
SETTING_LEFT = "Check the newer choice before changing it."
SETTING_FAILED = "I couldn’t confirm that."
SETTING_EXPIRED = "Review the current setting before changing it."
SETTING_UNAVAILABLE = "I couldn’t read the current choice."
SETTING_UNDO_MISSING = "I don’t have an earlier setting to restore."
SETTING_GUESS = "Choose a listed value to review it."
SETTING_LIMIT = "Choose a value between {low} and {high}."
SETTING_OPEN = "Open {page}"
SETTING_OPENED = "I asked {window} to open {page}."
SETTING_HANDOFF = {
    "mouse": ("Mouse", "Check which mouse effects are available in Studio."),
    "fluid": ("Mouse", "Mouse effects are off here. Check the active Deck and Fluid in Studio."),
    "ride": ("Decks", "I need a working Deck I can switch back to. Review the active Deck in Studio."),
    "local": ("{window}", "This Deck has its own choice. Review that choice in {window} first."),
    "buttons": ("Cursor", "Review which mouse button will be primary in {window}."),
    "cap": ("Cursor", "This limit protects the display’s pointer. Review it in Studio."),
    "warmth": ("{window}", "Afterglow controls screen warmth. Ask me about the screen."),
    "fit": ("Cursor", "Review the pointer and its size in Studio."),
    "longboard": ("Decks", "Choose a Deck in Studio to review its extra effects."),
    "windows": ("Windows", "Review the active Deck’s window settings in Studio."),
    "appearance": ("Fonts and icons", "Review the active appearance choices in Studio."),
    "password": ("Passwords", "Review sign-in and unlock choices in {window}."),
    "boot": ("Boot", "Boot changes need administrator approval. Review them in {window}."),
    "updates": ("Updates", "Use the updater to review and install a release."),
    "privacy": ("Privacy", "Choose what the desktop can send in Toggles, under Privacy."),
    "report": ("Bro Signal", "You can review reporting preferences in {window}."),
    "unsupported": ("{window}", "I need a current value and a way back to change this. Review it in {window}."),
    "duration": ("{window}", "This setting has no automatic return. You can choose a lasting change in {window}."),
    "linked": ("Top Shelf", "This also changes another preference. Review both in Studio."),
    "session": ("Top Shelf", "Review session controls in {window}."),
    "capture": ("Top Shelf", "The visualizer uses a live audio stream. Review it in Studio."),
    "network": ("Top Shelf", "Review weather and its connection settings in Studio."),
    "prism": ("Top Shelf", "This shell isn’t using Prism motion controls. Check the notification style in Studio."),
    "battery": ("Top Shelf", "I can’t see a battery on this computer. Check the bar layout in Studio."),
    "usage": ("Top Shelf", "Claude and Codex usage comes from T3 Code. It appears here once T3 Code is set up."),
    "hidden": ("Top Shelf", "The battery indicator is hidden. Show it before changing its look."),
    "island": ("Top Shelf", "This layout has no active island events. Check the layout in Studio."),
}
SETTING_OWNERS = {"notices": "System Notices", "bar": "Top Shelf", "style": "Fit", "cursor": "Fit",
                  "deck": "LongBoard", "windows": "LongBoard", "mouse": "Fluid",
                  "bigbro": "Big Bro", "copies": "Toggles", "privacy": "Toggles"}

# The category player uses the owner's labels, pictures and descriptions.
UI.update(listButton="One at a time", listPaused="Paused", listResume="Keep going",
          listCurrent="In use", listUsing="Using", listWorking="Checking…")
LIST_NAMES = {"deck.name": "Decks", "bar.battery-skin": "Battery styles", "mouse.effect": "Mouse effects"}
LIST_POSITION = "{number} of {count}"
LIST_NOW = "You’re using {value}."
LIST_FIRST = "That’s the first one."
LIST_MISSING = "Pick a number from 1 to {count}."
LIST_MORE = "{count} more to try."
LIST_DONE = "That’s the last one."
LIST_TRY = "Press Enter to try it, or type “skip” to move on."
LIST_BUTTONS = {
    "pick": ("Use this one", "check"), "stop": ("Stop", "close"), "back": ("Go back", "left"),
    "skip": ("Skip", "right"), "slower": ("Slower", "clock"), "resume": ("Keep going", "player-play"),
    "more": ("More", "right"), "again": ("Start over", "restore"),
}

# Screen color
GLOW = "Afterglow"
GLOW_WARM = "Afterglow is warming the screen at {value}%."
GLOW_COOL = "The screen is at its usual color."
GLOW_PAUSED = "Afterglow is paused."
GLOW_NEXT = "Your evening schedule changes the colors at {end}."
GLOW_TIMER = "The timer ends at {end}."
GLOW_NO_TIMER = "It stays on until you turn it off."
GLOW_OFF = "There’s no scheduled change."
GLOW_HELD = "This Deck sets the screen color."
GLOW_HELD_NEXT = "Choose another Deck to use your Afterglow settings."
GLOW_REFUSED = "Afterglow couldn’t adjust every display."
GLOW_RETRY = "Check Afterglow again once the display is ready."
GLOW_WAIT = "The screen is still adjusting. Check again in a moment."
GLOW_NEEDS_PLACE = "Afterglow needs a city to follow the sun."
GLOW_START = "Warm the screen"
GLOW_PAUSE = "See the original colors"
GLOW_PICK = "How long should I warm the screen at {value}%?"
GLOW_PICK_PAUSE = "How long should I pause Afterglow?"
GLOW_LENGTH = "Pick a whole number of minutes, from one minute to seven days."
GLOW_EARLY = "Choose Put back to finish early."
GLOW_UNDO = "This ends the timer now. Your usual settings take over."
GLOW_EXPIRED = "I don’t have a screen timer to put back."
GLOW_END = "End the screen timer now?"
GLOW_TURN = "Warm the screen for {length}?"
GLOW_TURN_OFF = "Pause Afterglow for {length}?"
GLOW_BACK = "Your usual Afterglow settings are back."
GLOW_ENDS = "Your usual settings take over at {end}, or sooner if you like."
GLOW_ORIGINAL = "Original colors"
GLOW_LABEL = "{value}% warmth"
GLOW_USUAL = "Usual settings"
GLOW_DIM = "Afterglow is softening the light."
GLOW_BRIGHTNESS = GLOW_DIM + " Pause it to compare."
BRIGHTNESS = "Screen brightness"
BRIGHT_PANEL = "The built-in screen’s backlight"
BRIGHT_DRIVER = "The backlight"
BRIGHT_READ = "{label} reads {value}%."
BRIGHT_SET = "{label} is set to {value}%."
BRIGHT_GAP = "It’s set to {value}%. Tap a brightness key and check again."
BRIGHT_UNKNOWN = "I can’t read a backlight here."
BRIGHT_MULTIPLE = "I found several backlight controls."
BRIGHT_KEYS = "Tap a brightness key and check again. For an external screen, use its own controls."
BRIGHT_CONTROLS = "Try the brightness keys on a laptop or the menu on an external screen."
LIGHT_NOW = "Your built-in screen is at {value}%."
LIGHT_PICK = "Choose a level or try one for a while."
LIGHT_DIM = "Dimmer · {value}%"
LIGHT_UP = "Brighter · {value}%"
LIGHT_TRY = "Try {value}% for a while"
LIGHT_FOR = "How long at {value}%?"
LIGHT_BEFORE = "It goes back to {value}% by itself. A brightness key ends the timer."
LIGHT_TITLE = "Change the built-in screen’s light?"
LIGHT_TIME = "{value}% for {length}"
LIGHT_ASK = "Put the brightness back?"
LIGHT_AGAIN = "This restores the earlier level until you change it again."
LIGHT_RETURN = "It goes back to {value}% at {end}, or sooner if you like."
LIGHT_DONE = "Brightness went from {before}% to {after}%."
LIGHT_HAND = "It stays there until you change it. Put back restores {value}%."
LIGHT_BACK = "Your built-in screen is back at {value}%."
LIGHT_GONE = "The brightness has changed since then."
LIGHT_RANGE = "Choose a brightness from {minimum}% to 100%."
LIGHT_LOW = "The lowest level I can set here is {minimum}%."
LIGHT_HOURS = "Choose from one minute to 24 hours."
LIGHT_NO_UNDO = "I don’t have an earlier brightness to restore."
LIGHT_NO_TIMER = "Raise the brightness to {minimum}% before starting a timer."
LIGHT_STEP = "That’s the closest step on this screen."
LIGHT_CHECK = "Check the brightness again or use your brightness keys."
LIGHT_APPLY = "Set brightness"
LIGHT_COMMAND = "bro set screen brightness to {value} percent"
LIGHT_LENGTH = " for {length}"
LIGHT_UNDO = "bro put the brightness back"
LIGHT_STATUS = "bro check screen brightness"
LIGHT_USAGE = "Try bro set screen brightness to 50 percent for 20 minutes."

HARDWARE = "Device checks"
# Send
POWER = "Power level"
POWER_LEVELS = {"full-send": "Full Send", "chill": "Chill", "locked-in": "Locked In"}
POWER_EFFECT = {
    "full-send": "You get all the effects in your Deck.",
    "chill": "Chill trims the blur and motion to save power.",
    "locked-in": "Locked In cuts effects for games. It can also pause automatic screen locking.",
}
POWER_CHARGER = "The charger is supplying power."
POWER_BATTERY = "You’re running on battery."
POWER_SAVER = "The system power profile is set to save energy."
POWER_HOT = "The heat rule is active."
POWER_GAME = "BrOS spotted a game, so the game rule takes priority."
POWER_SOURCE_UNKNOWN = "BrOS can’t read the power source, so it’s using the plugged-in rule."
POWER_ON = "{level} is on."
POWER_UNTIL = "{level} is on until {time}."
POWER_PINNED = "You’ve set {level} by hand."
POWER_AUTO_WOULD = "Automatic would pick {level}. {reason}"
POWER_RETURN_AUTO = "Afterward, BrOS will choose again."
POWER_RETURN_PIN = "Afterward, it goes back to {level}."
POWER_SUMMARY = "Full Send keeps every effect. Chill trims the blur and motion. Locked In gives games priority."
POWER_AUTO = "Let BrOS choose"
POWER_AUTOMATIC = "Automatic"
POWER_SHORT_UNTIL = "Until {time}"
POWER_FOLLOW = "BrOS will follow your power and game rules again."
POWER_KEEP = "This stays on until you choose another level or let BrOS decide."
POWER_LENGTH = "{level} for {length}"
POWER_HOW_LONG = "How long should {level} stay on?"
POWER_PICK = "See the three levels"
POWER_MANUAL = "Until I change it"
POWER_ASK = "Switch power levels?"
POWER_CONFIRM = "Switch"
POWER_END = "End power timer"
POWER_NO_TIMER = "There’s no power timer running."
POWER_LAST = "The last level I saw was {level}."
POWER_BAIL = "Bail is holding the effects off."
POWER_OFFLINE = "I can’t verify live changes here. Check Send in Toggles."
POWER_PAGE = "Open Power saving"
POWER_CHANGED = "The power choice changed."
POWER_RANGE = "Choose a power level for 1 minute to 24 hours."
POWER_CHECK = "Check the current level and try again."
POWER_UNKNOWN = "I don’t have a power reading yet."
POWER_RESTORED = "I put your earlier power rule back."

BATTERY = "Battery"
BATTERY_HEALTH = "Battery health"
BATTERY_CHARGER = "Is the charger keeping up?"
BATTERY_NOW = "Charge and time left"
BATTERY_MISSING = "I don’t see a system battery."
BATTERY_CAP = "{n}% left."
BATTERY_NO_CAP = "The battery isn’t reporting its charge."
BATTERY_HELD = "Plugged in. Charging is paused."
BATTERY_FULL = "The battery is full."
BATTERY_CONNECTED = "The charger is connected."
BATTERY_UNPLUGGED = "BrOS doesn’t see a connected charger."
BATTERY_DISAGREE = "The battery reports charging, but the charger reads offline."
BATTERY_PLUG = "Reconnect the charger, then check again."
BATTERY_NO_AC = "I can’t read the charger connection."
BATTERY_GAIN = "The battery is charging."
BATTERY_DRAIN = "The battery is losing charge."
BATTERY_FALL = "Plugged in and losing charge."
BATTERY_DIRECT = "Try the laptop’s own charger without a dock. Check again with the same apps running."
BATTERY_PAUSED = "The battery isn’t charging now."
BATTERY_LEFT = "About {span} left at this pace."
BATTERY_DYING = "Under a minute left at this pace."
BATTERY_SOON = "Under a minute to full at this pace."
BATTERY_UNTIL_FULL = "About {span} to full at this pace."
BATTERY_NO_RATE = "I need a discharge rate to estimate time left."
BATTERY_NO_TIME = "I can’t estimate time left from these readings."
BATTERY_START = "Check again once the movie is playing."
BATTERY_RECHECK = "Check again with the apps you’ll use."
BATTERY_ON_BATTERY = "Check again on battery power to estimate how long it will last."
BATTERY_SHORT = "About {span} short."
BATTERY_SPARE = "About {span} to spare."
BATTERY_CLOSE = "That’s close. Keep the charger handy."
BATTERY_MINUTE = "under a minute"
BATTERY_TIME = "{hours} {minutes}"
BATTERY_IN = "{watts:.1f} W going in"
BATTERY_OUT = "{watts:.1f} W going out"
BATTERY_STAMP = "Checked at {time}"
BATTERY_CAPACITY = "A full charge holds {n}% of the original capacity."
BATTERY_LOST = "About {n}% less than new."
BATTERY_ORIGINAL = "It holds its original capacity."
BATTERY_NO_HEALTH = "I can’t compare this battery with new."
BATTERY_NEED_HEALTH = "I need both the full and original capacities."
BATTERY_COUNTS = "{full:.1f} Wh full · {design:.1f} Wh new"
BATTERY_MAH = "{full:,.0f} mAh full · {design:,.0f} mAh new"
BATTERY_CYCLES = ("1 cycle", "{n:,} cycles")
BATTERY_PACK = "Battery {n}"
BATTERY_PORTION = "{n}% charged"
BATTERY_CONDITION = "{n}% of new"
BATTERY_NO_VALUE = "No reading"
BATTERY_FOR = "Battery · {span}"
MODEL = "Computer model"
MODEL_UNKNOWN = "I couldn’t find a model name."
MODEL_HELP = "Check the label on the case or the bottom of your laptop."
MODEL_FOUND = "That’s the model BrOS found on this computer."
CAMERAS = "Cameras"
CAMERA_FOUND = "BrOS sees these video inputs."
CAMERA_CHECK = "Check the lens cover and select the right input in your app."
CAMERA_NONE = "I don’t see a camera input."
CAMERA_HELP = "Check the camera switch or reconnect the cable, then check again."
PADS = "Game controllers"
PAD_NONE = "I don’t see a controller."
PAD_CONNECT = "Plug it in or connect it from Bluetooth on Top Shelf, then check again."
PAD_ROW = "{number} · {name}"
PAD_BUS = "{name} · {bus}"
PAD_WHICH = "Which controller should I check?"
PAD_CHOOSE = "If they look alike, unplug one and check again."
PAD_PLAYER = "Your game picks player one."
PAD_SLOTS = "Here’s the order BrOS sees. Select a controller to test its buttons."
PAD_ORDER_UNKNOWN = "I can’t confirm the order. Check the controller list in the game."
PAD_CONNECTED = "BrOS sees your controller."
PAD_SPOKEN = "{name}. {state}"
PAD_CHARGE = "The battery is at {value}%."
PAD_PERCENT = "{value}%"
PAD_NO_CHARGE = "This controller isn’t reporting a charge."
PAD_TRY = "Choose Test buttons to check that a press reaches BrOS."
PAD_UNSUPPORTED = "I can’t test its buttons on this connection. Try a USB data cable."
PAD_TEST = "Test buttons"
PAD_PRESS = "Press a button on the controller."
PAD_FOR = "I’ll stop after one press or {seconds} seconds. You can stop sooner."
PAD_STOP = "Stop test"
PAD_RESULT = {
    "pressed": ("BrOS got that press.", "If the game missed it, select this controller in the game’s settings."),
    "timeout": ("I didn’t get a press.", "Try a different button or reconnect the controller."),
    "lost": ("I lost that controller.", "Check the connection and choose the controller again."),
    "unavailable": ("I couldn’t read its buttons.", "Reconnect the controller and check again."),
    "stopped": ("Button test stopped.", ""),
}

NETWORK = "Connections"
OPEN_HARDWARE = "See in Hardware"
HARDWARE_ASKED = "I asked Hardware to show the device."
HARDWARE_MISSING = "I couldn’t open Hardware. Try it from the launcher."
WIFI = "Wi-Fi"
WIRED = "Ethernet"
BT = "Bluetooth"
BT_CONTROLS = "Open Bluetooth"
BT_OPENED = "I opened Bluetooth on the bar."
BT_UNAVAILABLE = "Bluetooth didn’t open. Try the Bluetooth icon on the bar."
LINK_NAMES = {"wifi": WIFI, "ethernet": WIRED}
OTHER_LINK = "another connection"
NO_DEFAULT = "I don’t see a default connection."
ROUTE_ONE = "{links} is the default connection."
ROUTES = "There’s more than one default route here. I see {links}."
ROUTE_TIP = "If a page won’t load, check the local connection below and try the page on another device."
NO_DEFAULT_TIP = "Check Wi-Fi or plug in a network cable, then check again."
WIFI_NAME = "Wi-Fi is connected to {name}."
WIFI_ON = "Wi-Fi is connected."
WIFI_MULTIPLE = "More than one Wi-Fi connection is active."
WIFI_REVIEW = "Check which adapter your app is using in Hardware."
WIFI_ON_TIP = "If sites won’t open, try the same network on another device."
SIGNAL_ONCE = "The signal reads {value}%. I have one reading so far."
SIGNAL_SECOND = "a second"
SIGNAL_SECONDS = "{seconds} seconds"
SIGNAL_CHANGE = "The signal was {before}% {elapsed} ago. It’s {after}% now."
WIFI_NEAR = "Move closer to the router and check again."
WIFI_COMPARE = "If sites won’t open, try this network on another device."
RADIO = {
    "hardware": ("A hardware switch is blocking Wi-Fi.", "Check the wireless key or the switch on the side of the computer."),
    "software": ("Wi-Fi is switched off in software.", "Check Airplane mode, then turn Wi-Fi on from Top Shelf."),
    "mixed": ("A Wi-Fi adapter is blocked.", "Check the wireless switch and Airplane mode."),
    "missing": ("I don’t see a Wi-Fi adapter.", "Check the wireless key or reconnect the USB adapter."),
    "off": ("Wi-Fi is off.", "Turn it on from Top Shelf and pick a network."),
    "idle": ("Wi-Fi is on. It isn’t connected.", "Open Wi-Fi on Top Shelf and pick a network."),
    "disconnected": ("Wi-Fi isn’t connected.", "Check the Wi-Fi switch on Top Shelf and pick a network."),
    "unknown": ("I see the Wi-Fi adapter.", "I couldn’t confirm a connection. Check Wi-Fi on Top Shelf."),
}
CABLE = {
    "missing": ("I don’t see an Ethernet adapter.", "Check the dock or plug in the adapter."),
    "disconnected": ("There’s no link on the cable.", "Push both ends in until they click, then check again."),
    "unknown": ("I couldn’t read the wired link.", "Check the link light beside the cable, then check again."),
}
CABLE_UP = "The cable has a link."
CABLE_SPEED = "The cable linked at {speed:,} Mb/s{duplex}."
DUPLEX = {"full": " in both directions at once", "half": " in one direction at a time"}
CABLE_FIRST = "I don’t have an earlier connection to compare."
CABLE_PREVIOUS = "At the last check, BrOS used {links}."
CABLE_NO_NETWORK = "The cable has a signal. I couldn’t confirm a network connection."
WIRED_MULTIPLE = "More than one Ethernet cable has a link."
WIRED_REVIEW = "Check each port in Hardware."
BT_CONNECTED = "These devices are connected."
BT_ONE = "{name} is connected over Bluetooth."
BT_COUNT = "{count} devices are connected over Bluetooth."
BT_ON = "Bluetooth is on."
BT_STATES = {
    "Radio on": ("Bluetooth is on.", "I don’t see a connected device. Choose one from Bluetooth on Top Shelf."),
    "Radio off": ("Bluetooth is off.", "Turn it on from Top Shelf to connect a device."),
    "Off at the hardware switch": ("A hardware switch is blocking Bluetooth.", "Check the wireless switch on your computer."),
    "unknown": ("I couldn’t read the Bluetooth radio.", "Check Bluetooth on Top Shelf."),
}

PRINTERS = "Printers"
PRINT_OFFLINE = "I couldn’t reach the print service."
PRINT_UNKNOWN = "I couldn’t read your print queue."
PRINT_RETRY = "Check Printers in Hardware, then try again."
PRINT_NONE = "I don’t see a printer set up."
PRINT_SETUP = "Open Hardware and choose Printing to add one. You can also choose Save as PDF in BrOS Print."
PRINT_DEFAULT = "{name} is the default printer."
PRINT_NO_DEFAULT = "There’s no default printer."
PRINT_DEFAULT_UNKNOWN = "I couldn’t confirm the default printer."
PRINT_PICK = "Check the printer in the Print window. BrOS can remember a different printer for each app."
PRINT_NO_JOB = "You have no active print jobs here."
PRINT_NO_JOB_HELP = "Check the printer tray and the printer selected in your app before sending another copy."
PRINT_COUNT = "I see {number} active print jobs."
PRINT_SEVERAL = "Here’s what the print queues report."
PRINT_PARTIAL = "I couldn’t check every queue."
PRINT_LOOK = "Choose a printer in Hardware for a closer look."
PRINT_JOBS = "My print jobs"
QUEUE_READY = "Queue ready"
QUEUE_PRINTING = "Printing"
QUEUE_CLOSED = "Not accepting new jobs"
QUEUE_STOPPED = "Queue paused"
QUEUE_UNKNOWN = "Queue status unknown"
QUEUE_STATUS = "{name} · {status}"
QUEUE_TIPS = {
    QUEUE_READY: "Press Ctrl+P in your app. In BrOS Print, choose Preview pages, check them, then press Print. If you already sent it, check My print jobs first.",
    QUEUE_PRINTING: "Check the output tray and the job’s progress.",
    QUEUE_CLOSED: "Check the printer’s display and ask the person who manages it to reopen the queue.",
    QUEUE_STOPPED: "Check the printer, then open Hardware from the launcher to review the queue.",
    QUEUE_UNKNOWN: "Check the printer’s display, then check again.",
}
PRINT_TIPS = {
    "Out of paper": "Refill the paper tray, then check again.",
    "Needs paper": "Load the paper size shown on the printer. Pages already in the queue can wait for paper.",
    "Paper jam": "Follow the printer’s instructions to clear the jam.",
    "Lid open": "Close the printer lid, then check again.",
    "Door open": "Close the printer door, then check again.",
    "Out of ink": "Replace the empty ink cartridge.",
    "Out of toner": "Replace the empty toner cartridge.",
    "Low ink": "Have a replacement ink cartridge ready.",
    "Low toner": "Have a replacement toner cartridge ready.",
    "Printer offline": "Wake the printer and check its cable or Wi-Fi connection.",
    "Output tray full": "Remove the printed pages from the tray.",
    "Queue paused": QUEUE_TIPS[QUEUE_STOPPED],
}
JOB_STATUS = "Job {number} · {name} · {state}"
JOB_STATES = {"WAITING": "Waiting", "HELD": "On hold", "PRINTING": "Printing", "STOPPED": "Stopped"}
JOB_TIPS = {
    "WAITING": "Check for a job ahead of yours in the queue.",
    "HELD": "Open Hardware from the launcher and review the held job before releasing it.",
    "PRINTING": "Check the printer’s display and the output tray.",
    "STOPPED": "Check the printer’s display before trying again.",
}

DND = "Do Not Disturb"
HUSH = "Sound and notices"
HUSH_ASK = "Quiet notices for an hour and mute sound?"
HUSH_MUTE = "Notices are quiet. Mute sound too?"
HUSH_NOTICES = "Sound is muted. Quiet notices for an hour?"
HUSH_MUTED = "Muted"
HUSH_HELD = "Sound stays muted until you turn it back on."
HUSH_SCOPE = HUSH_HELD + " Priority alerts can still appear."
HUSH_START = "Quiet things down"
HUSH_UNTIL = "Sound muted. Notices quiet until {end}."
HUSH_ALREADY = "Sound muted. Notices quiet."
HUSH_RESTORE = "Put sound and notices back?"
HUSH_FAILED = "I couldn’t confirm the mute switch."
HUSH_NOT_CONFIRMED = "Sound muted. I couldn’t confirm Do Not Disturb."
HUSH_CHECK = "Check the mute switch in Mixer."
HUSH_BACK = "I undid the changes."
DND_MENU = "Quiet notifications for a while"
DND_ASK = "How long should I quiet notifications?"
DND_FOR = "Quiet notifications for {length}?"
DND_START = "Quiet notifications"
DND_END = "End the quiet timer"
DND_SCOPE = "Ordinary pop-ups and their sounds pause. Priority alerts can still come through."
DND_REVIEW = DND_SCOPE + " Choose Put back to end it early."
DND_RESUME = "Ordinary notifications can appear again. You can start another timer from Settings."
DND_MANUAL = "Do Not Disturb is on without a timer."
DND_SWITCH = "Open Top Shelf with Super+X to check the switch."
DND_OFF = "Do Not Disturb is off."
DND_UNTIL = "Quiet until {end}."
DND_NOW = "Now"
DND_TARGET = "Quiet until {end}"
DND_NORMAL = "Regular alerts"
DND_OLDER = "The timer isn’t available in this session. You can still switch Do Not Disturb on or off."
DND_PANEL = "Open the Do Not Disturb switch"
DND_OPENED = "Choose Do Not Disturb in Top Shelf."
DND_HELD = "The timer ended. Do Not Disturb is still on."
DND_BACK = "Notifications are back."
DND_STALE = "Do Not Disturb changed since I checked."
DND_UNAVAILABLE = "I couldn’t read the quiet timer."
DND_CHECK = "Check Do Not Disturb in Top Shelf with Super+X."
DND_LENGTH = "Choose a whole number of minutes, from one minute to seven days."

BAR_CLOCK = "The clock on the bar"
BAR_CLOCK_NOW = "That’s how the clock on the bar would read now."
BAR_CLOCK_PUT = "Put it on the bar"
BAR_CLOCK_DONE = "It’s on the bar."
BAR_CLOCK_STALE = "The clock on the bar changed since I looked. Ask me again."
BAR_CLOCK_ASK = "Give me a time or a date as an example, like Wednesday December 12, 3:45 PM."

TIMER = "Timer"
TIMERS = "Timers"
TIMER_LEFT = "{length} left"
TIMER_ENDS = "Rings at {end}"
TIMER_RINGS = "You get a notice and your notification sound at the end, even while I’m closed."
TIMER_START = "Start timer"
TIMER_STOP = "Cancel timer"
TIMER_NEW = "Set a timer"
TIMER_CANCEL = "Cancel the {name}"
TIMER_ASK = "How long?"
TIMER_ASK_BODY = "Say a length, like twenty minutes, or pick one."
TIMER_WHICH = "Which one?"
TIMER_CANCELED = "Put back restarts it, still ending at {end}."
TIMER_CANCELED_ALL = "Put back restarts them with the ends they had."
TIMER_FAILED = "I couldn’t start that timer."
TIMER_FAILED_CANCEL = "I couldn’t cancel that."
# What he says aloud about timers. They're heard from across a kitchen: the number early, one thought, no filler.
# {title} is the timer's own name ("Pizza"), {name} is how to point at it ("pizza timer", "10-minute timer"),
# and {what} starts a sentence with either ("Pizza", "The 10-minute timer").
# Only the two that can be heard ten times a day take turns. No voice approves a card, so a question names the key.
TIMER_SAY_SET = ("{length}. Starting now.", "{length}, counting down.", "{length} on the clock.")
TIMER_SAY_SET_NAMED = ("{title}, {length}.", "{title}. {length}, counting down.", "{title}. {length} on the clock.")
TIMER_SAY_START = "{length}. Enter starts it."
TIMER_SAY_START_NAMED = "{title}, {length}. Enter starts it."
TIMER_SAY_LEFT = "{length} left."
TIMER_SAY_LEFT_NAMED = "{title}, {length} left."
TIMER_SAY_SEVERAL = "{count} timers. {what} is next, with {length} left."
TIMER_SAY_NONE = "No timers running."
TIMER_SAY_CANCEL = "Cancel the {name}? Press Enter."
TIMER_SAY_CANCEL_ALL = "Cancel all {count}? Press Enter."
TIMER_SAY_CANCELED = "Canceled the {name}."
TIMER_SAY_CANCELED_ALL = "Canceled all {count}."
TIMER_SAY_RETURN = "Bring back the {name}? Press Enter."
TIMER_SAY_RETURN_ALL = "Bring back all {count}? Press Enter."
TIMER_SAY_BACK = "The {name} is back. {length} left."
TIMER_SAY_BACK_ALL = "All {count} are back."
TIMER_SAY_WHICH = "Which one? {names}?"          # “Tea, pizza or the 10-minute one?” A bare name answers it.
TIMER_SAY_WHICH_MANY = "Which of the {count}? Say its name, or all."

# The wake phrase: telling it, changing it, putting it back, and refusing one. wake_phrase.py words the reason
# for a refusal and it is said whole. He listens for the phrase only while the Hey Bro switch is on.
WAKE_PHRASE_IS = "It’s “{now}”."
WAKE_PHRASE_HOW = "Say it and I wake up. Words close to it can wake me too."
WAKE_PHRASE_OFF = "Listening is off. Ask me to turn on Hey Bro."
WAKE_PHRASE_ASK = "Switch to “{target}”? Press Enter."
WAKE_PHRASE_RETURN = "Go back to “{target}”? Press Enter."
WAKE_PHRASE_SWAP = "“{target}” replaces “{source}” right away."
WAKE_PHRASE_SET = "“{target}” it is."
WAKE_PHRASE_SET_OFF = "“{target}” it is, once listening is on."
WAKE_PHRASE_BACK = "Back to “{target}”."
WAKE_PHRASE_NOW = "It works right away."
WAKE_PHRASE_SAME = "It’s “{now}” already."
WAKE_PHRASE_NO = "Not that one. {reason}"

# Reminders and alarms, for the cards and notices built on the timer engine. {when} is the real day and time as
# it reads inside a sentence ("Saturday at 6 PM", "today at 6:40 PM", "tomorrow at 9 AM", "every Tuesday at 9 AM",
# "when you get back"), {When} is the same with its first letter capital, and {what} is their own words
# ("call Oz"). SAY lines are heard, the others are shown.
REMINDER = "Reminder"                               # all the lock screen says
REMINDERS = "Reminders"
REMINDER_SAY_SET = "{When}: {what}."                # says back what he understood, and nothing else
REMINDER_SET = "{When}: {what}"
REMINDER_SET_BODY = "It stays on screen until you answer it."
REMINDER_SAY_WHEN = "When?"
REMINDER_WHEN = "When should I remind you?"
REMINDER_SAY_WHAT = "Remind you of what?"
REMINDER_SAY_EITHER = "{first}, or {second}?"       # two times the words could mean, never a guess
REMINDER_EITHER = "Which did you mean?"
REMINDER_SAY_DUE = "Reminder: {what}."
REMINDER_SAY_SEVERAL = "{count} reminders. First, {what}."
REMINDER_SEVERAL = "{count} reminders are due"
REMINDER_SAY_MISSED = "This was due {when}: {what}."  # the PC was off or asleep. No blame, just when.
REMINDER_MISSED = "Due {when}"
REMINDER_SAY_MISSED_SEVERAL = "{count} came due while the PC was off. First, {what}."
REMINDER_MISSED_SEVERAL = "{count} came due while the PC was off"
REMINDER_DONE = "Done"
REMINDER_LATER = "In 10 minutes"
REMINDER_TOMORROW = "Tomorrow"
REMINDER_SAY_SNOOZED = "I’ll ask again {when}."
REMINDER_SNOOZED = "Again {when}"
REMINDER_SAY_DONE = "Checked off."
REMINDER_SAY_DONE_REPEATS = "Checked off. Next one, {when}."
REMINDER_NEXT = "Next: {when}"
REMINDER_SAY_NONE = "No reminders waiting."
REMINDER_SAY_LIST = "{count} reminders. Next, {when}: {what}."
REMINDER_SAY_MOVED = "Moved to {when}."
REMINDER_SAY_REMOVED = "It’s off the list."
REMINDER_SAY_CLEARED = "All {count} are off the list."
REMINDER_QUIET = "It waits until quiet time ends."
REMINDER_LOUD = "It comes through quiet time."
REMINDER_FAILED = "That reminder isn’t set."        # the timer behind it couldn't start: no false promise
ALARM = "Alarm"
ALARM_SAY_SET = "Alarm, {when}."
ALARM_SET_BODY = "It wakes a sleeping PC. A PC that’s shut down stays off."
ALARM_SAY_DUE = "It’s {time}."
ALARM_STOP = "Stop"
# Buttons stay plain. The three lines are his.
ALARM_SET = "Set alarm"
ALARM_NONE = "No alarms set."
ALARM_FAILED = "I couldn’t set that alarm."
REMINDER_ADD = "Set reminder"
REMINDER_CHANGE = "Change it"
REMINDER_OTHER = "Make it {time}"                   # the other half of the day, after a bare “at 6”
REMINDER_REMOVE = "Remove it"
REMINDER_REMOVE_ALL = "Remove all {count}"
TIMER_AGAIN = "Sign out and back in, then ask me again."

# Talk to type: a small sign by the text box. It is typing, so these are labels and never his voice.
TALK_TYPE_LISTENING = "Listening…"
TALK_TYPE_NOTHING = "Nothing heard."
TALK_TYPE_NO_MIC = "No microphone."
TALK_TYPE_MIC_OFF = "The microphone is off. Turn it on from the bar."
TALK_TYPE_MIC_BUSY = "Another app has the microphone."
TALK_TYPE_STOPPED = "Stopped. Nothing typed."

AWAKE = "Stay awake"
AWAKE_MENU = "Keep the screen on for a while"
AWAKE_ASK = "How long should it stay on?"
AWAKE_SCOPE = "Automatic locking and sleep will wait. You can still lock the screen with Super+L."
AWAKE_LENGTH = "Choose from one minute to 24 hours. Automatic locking and sleep will wait."
AWAKE_NORMAL = "Usual timers"
AWAKE_OFF = "The usual timers are in effect."
AWAKE_AGAIN = "Choose a length to pause automatic locking and sleep."
AWAKE_RESTORED = "The usual lock and sleep timers are back."
AWAKE_TARGET = "Awake until {end}"
AWAKE_UNTIL = "The screen stays on until {end}."
AWAKE_ACTIVE = "Automatic locking and sleep resume then. Choose Put back to end it early."
AWAKE_MANUAL = "The screen is set to stay on without a timer."
AWAKE_ELSEWHERE = "To end it, run “bro let it sleep”."
AWAKE_FOR = "Keep the screen on for {length}?"
AWAKE_REVIEW = "Automatic locking and sleep will wait until then. Choose Put back to end it early."
AWAKE_START = "Keep it on"
AWAKE_END = "End the stay-awake timer?"
AWAKE_RESUME = "The usual lock and sleep timers will start again."
AWAKE_STALE = "The timer changed since I checked."
AWAKE_MISSING = "I couldn’t read the stay-awake timer."
AWAKE_OLDER = "Use “{command}” in a terminal to keep the screen on."
AWAKE_NOT_READY = "Wake the screen and unlock it first."
AWAKE_COMMAND = "bro stay awake for {length}"
AWAKE_STOP = "bro let it sleep"
AWAKE_LOCK = "Lock the screen"
AWAKE_LOCK_ASK = "Lock the screen now?"
AWAKE_LOCK_SCOPE = "The computer stays awake until {end}. Leave the lid open. Unlock it when you return."
AWAKE_LOCKED = "The screen is locked."
AWAKE_LOCK_CHECK = "Press Super+L and check that the lock screen appears."
AWAKE_AWAY = "Leave the lid open and press Super+L to lock the screen before you go."
AWAKE_PLAYING = "The keyboard and mouse can sit idle while you play with a controller."

SCENE = "Quiet scene"
SCENE_MENU = "Hold a scene or start Movie Night"
SCENE_KEEP = "Hold this scene"
SCENE_MOVIE = "Movie Night"
SCENE_LENGTH = "How long should this last?"
SCENE_SCOPE = "I’ll keep the screen colors steady and quiet ordinary notifications. Priority alerts can still come through."
MOVIE_SCOPE = "I’ll keep the original colors and quiet ordinary notifications. Priority alerts can still come through."
SCENE_FOR = "Hold this scene for {length}?"
MOVIE_FOR = "Movie Night for {length}?"
SCENE_REVIEW = "{colors}. I’ll quiet ordinary notifications and their sounds. Priority alerts can still come through. Choose Put back to end both timers early."
SCENE_START = "Start the scene"
SCENE_END = "End this scene early?"
SCENE_RETURN = "Notifications can come through again. Afterglow goes back to your usual settings."
SCENE_UNTIL = "Your scene runs until {end}."
SCENE_ACTIVE_WARM = "The screen will stay warm, with ordinary notifications paused."
SCENE_ACTIVE_TRUE = "You’ll see the original colors. Ordinary notifications are quiet."
SCENE_DND = "Do Not Disturb is already on."
SCENE_CHECK_DND = "Check the switch or its timer before starting a scene."
SCENE_GLOW = "Afterglow can’t hold these colors right now."
SCENE_CHECK_GLOW = "Check the current schedule and timer in Afterglow."
SCENE_CHANGED = "The scene settings changed since I checked."
SCENE_ONE = "Choose Put back to end the remaining timer."
SCENE_NONE = "There’s no scene running."
SCENE_UNAVAILABLE = "I couldn’t check both timers."
SCENE_FADING = "The colors are still changing."
SCENE_RETRY = "Check the scene again in a moment."
SCENE_UNWOUND = "Both timers are off."
SCENE_NORMAL = "You’re back to your usual colors and notifications."
SCENE_BACK = "The scene ended."
SCENE_COLORS_BACK = "Afterglow is back on its usual schedule."
SCENE_MANUAL = "I kept your later choice."

# Verified removable-drive copies.
BACKUP = "Backup"
BACKUP_READY = "Is my backup drive ready?"
COPY_COMMAND = {True: "bro turn on Check every file", False: "bro turn off Check every file",
                "get": "bro is Check every file on", "reset": "bro reset Check every file"}
COPY_EFFECT = {True: "I’ll read back every file on future copies. That takes extra time.",
               False: "I’ll check file sizes only on future copies."}
BACKUP_DRIVES = "Which drive should get the copy?"
BACKUP_SPACE = "{space} free"
BACKUP_GOOD = "{drive} has {space} free."
BACKUP_FOLDERS = "Which folder would you miss most?"
BACKUP_STEP = "Pick one folder. I’ll check that it fits before you copy it."
BACKUP_CONNECT = "Open a USB drive in Files."
BACKUP_MOUNT = "Choose the drive in the sidebar, then check again."
BACKUP_NONE = "I couldn’t find a local folder to copy."
BACKUP_LOCAL = "Choose Documents, Pictures, Videos, Music, Desktop or Downloads in Home."
BACKUP_NAME = "{folder} - {date}"
BACKUP_PART = "Incomplete - {name} - {suffix}"
BACKUP_COUNT = "Checking {folder}…"
BACKUP_ONE = "1 file"
BACKUP_MANY = "{n:,} files"
BACKUP_TALLY = "{count} · {size}"
BACKUP_TITLE = "Copy {count}?"
BACKUP_SCOPE = "{size} in a new dated folder. Your originals stay here. {cost} Remove the copy later in Files."
COPY_SHORT = "under a second"
COPY_TIME = "about {length}"
BACKUP_FIRST = "I’ll read back every file and time the extra check as I go."
BACKUP_ESTIMATE = "Reading back every file adds {duration} at this drive’s last speed."
BACKUP_ETA = "Time left · {duration}."
BACKUP_LIVE = "Checking adds {duration}."
BACKUP_OFF = "Check every file is off. I’ll wait for the drive to finish writing and check file sizes only."
BACKUP_OFF_DONE = "The drive finished writing. I checked file sizes only."
BACKUP_COPIED = "Copied {count}."
BACKUP_GO = "Make the copy"
BACKUP_STOP = "Stop"
BACKUP_SPACE_FAIL = "{drive} is nearly full."
BACKUP_READ_ONLY = "{drive} is read-only."
BACKUP_UNRELIABLE = "I couldn’t verify the last copy on {drive}."
BACKUP_NEW = "Choose a different drive, then check again."
BACKUP_FORMAT = "This drive can’t hold these files."
BACKUP_FILENAME = "Rename • {name}"
BACKUP_OVERSIZE = "Over the FAT32 limit • {name}"
BACKUP_NEXT = "Show the next files"
BACKUP_RENAME = "In Files, rename these items without the special characters. Then check again."
BACKUP_PUNCTUATION = "In Files, remove {marks} from these names. Then check again."
BACKUP_LIMIT = "FAT32 needs each file to be smaller than 4 GiB. Try a drive formatted as exFAT or ext4."
BACKUP_PROBLEMS = "Choose a drive that can hold larger files and these names, such as ext4."
BACKUP_FAILED = "I couldn’t confirm the copy."
BACKUP_ERRORS = {
    "sleep": "I couldn’t keep the computer awake for this copy. Try again after signing in.",
    "unreliable": "The previous copy on this drive failed. Choose a different drive.",
    "lost": "Check the drive in Files for a folder marked Incomplete before starting again.",
    "preference": "Review Check every file in Toggles, then ask for the copy again.",
    "drive": "The drive changed or disconnected. Open it in Files and check again.",
    "source": "Use a folder in Home and a separate USB drive.",
    "link": "This folder includes a link, another drive or a special file. Choose a folder of ordinary files.",
    "changed": "The folder changed. Save your work and start a new copy.",
    "empty": "This folder is empty. Choose another one.",
    "limit": "This folder is too large to check here. Copy it in Files.",
    "read_only": "This drive is read-only. Choose a writable drive.",
    "full": "There isn’t enough room to finish safely. Choose a drive with more space.",
    "write": "The drive couldn’t take the whole copy. Try a different drive.",
    "verify": "The drive returned damaged data after six passes. Use a different drive.",
    "unsupported": "I couldn’t read directly from this drive. Choose a drive that supports direct reads.",
    "destination": "The copy changed while I was checking it. Start a new copy.",
    "size": "A file on the drive has the wrong size. Try a different drive.",
    "read": "Check the drive and folder in Files, then try again.",
}
BACKUP_BAD = "I can’t copy this folder."
BACKUP_PHASE = {
    "recheck": "Checking {folder} again…",
    "write": "Copying to {drive}…",
    "verify": "Reading back from {drive}…",
    "repair": "Rechecking repaired blocks on {drive}…",
    "sizes": "Comparing file sizes…",
    "final": "Checking the originals…",
}
BACKUP_PROGRESS = "{done} of {size} · {count:,} of {n:,} files"
BACKUP_STOP_INFO = "Stopping leaves the folder marked Incomplete."
BACKUP_STOPPED = "I stopped the copy."
BACKUP_CANCELED = "I stopped checking."
BACKUP_LEFT = "The folder on {drive} is marked Incomplete. Keep your originals."
BACKUP_VERIFIED = "All {n:,} files match."
BACKUP_VERIFIED_ONE = "The file matches."
BACKUP_REPAIRED = "I rewrote damaged blocks and checked the files again."
BACKUP_DONE = "{size} on {drive}. Open the copy in Files, then choose Eject and wait until it’s safe to unplug."
BACKUP_OPEN = "Open Files"
BACKUP_SHOW = "Show the copy in Files"
BACKUP_MANAGE = "Your original is still in Home. You can remove the separate copy in Files."
BACKUP_MISSING = "Open the backup drive in Files to find the copy."
BACKUP_OPENED = "I opened the copy in Files."
JOB_BACKUP = "{folder} backup"
JOB_HOLD = "Backing up {folder}"
JOB_READY = "{folder} backup complete on {drive}."
JOB_SIZES = "I copied {folder} and checked file sizes."
JOB_FAILED = "I couldn’t finish the {folder} backup."
JOB_ENDED = "I stopped the {folder} backup."
JOB_LOST = "The {folder} backup stopped."
JOB_SEE = "Show in Files"
JOB_RETRY = "Try again"
JOB_AFTER = "After the {name}"
JOB_WAIT = "Waiting for {drive}."
JOB_REMAINING = "{time} left"
JOB_STOPPING = "Stopping the {name}…"
JOB_STOP = "Stop the {name}?"
JOB_STARTED = "You can close the window. I’ll let you know when it’s ready."
JOB_STOPPED = "I couldn’t start the backup. Check the free space in Home and try again."
JOB_EMPTY = "I don’t have any work in progress."
JOB_NONE = "I haven’t made a backup here yet."
JOB_GONE = "That job is no longer available."
JOB_BACKUPS = "Your backups"
JOB_TASKS = "Your jobs"
JOB_WHICH_STOP = "Which one should I stop?"
JOB_COUNT = "{n} jobs"
JOB_ONE = "1 job"
JOB_STATE = {"waiting": "Waiting", "running": "Working", "done": "Done", "failed": "Failed", "stopped": "Stopped"}
JOB_LIST = "Show my jobs"
JOB_SLOT = "{name} · {state}"
JOB_NOW = "Just finished"
UI.update(jobStop=BACKUP_STOP, jobList=JOB_LIST, jobNow=JOB_NOW)

# Recent local changes.
RECENT = "Recent changes"
RECENT_SCOPE = {"all": RECENT, "apps": "Apps installed", "settings": "Settings",
                "installs": "Apps and packages installed", "updates": "Updates"}
RECENT_WHEN = {"recent": "The last three days", "today": "Today’s changes", "yesterday": "Yesterday’s changes"}
RECENT_ROW = "{name} · {when}"
RECENT_SAY = "{title}. Most recent, {name}."
RECENT_MORE = "Show earlier changes"
RECENT_FIRST = "Most recent first"
RECENT_BACK = "Back to changes"
RECENT_ALL = "See all changes from the last three days"
RECENT_NONE = "I found no changes recorded for that time."
RECENT_APP = {"install": "{app} installed", "update": "{app} updated",
              "remove": "{app} removed", "uninstall": "{app} removed"}
RECENT_PACKAGE = {"install": "{name} package installed", "update": "{name} updated", "remove": "{name} removed"}
RECENT_PACKAGES = {"install": "{n} packages installed", "update": "{n} packages updated",
                   "remove": "{n} packages removed"}
RECENT_MORE_PACKAGES = "And {n} more."
RECENT_FLATPAK = "Flatpak recorded this change on this computer."
RECENT_GROUPS = {"bar": "Top Shelf", "notices": "System Notices", "mouse": "Mouse effects",
                 "plasma": "Plasma", "updates": "Updates", "saving": "Power saving",
                 "cursor": "Pointer", "style": "Appearance", "windows": "Windows", "copies": "Big Bro"}
RECENT_FILE = "{group} settings saved"
RECENT_FILE_TIP = "This is when the settings file was saved. Open the page to see the current choices."
RECENT_DECK = "Deck · {deck}"
RECENT_DECKS = "Choose a Deck"
RECENT_RIDE = "A Deck can change the wallpaper, colors and effects. Pick a Deck to try another look."
RECENT_POWER = "Power · {level}"
RECENT_LEVELS = {"chill": "Chill", "full-send": "Full Send", "locked-in": "Locked In"}
RECENT_POWER_TIP = "Power saving shows which level BrOS uses on battery and when plugged in."
RECENT_RECOVERY = "Desktop recovery"
RECENT_RECOVERY_TIP = "BrOS recorded a change to desktop recovery mode."
RECENT_RELEASE = "BrOS updated to {version}"
RECENT_SYSTEM = "BrOS {version} is installed"
RECENT_RELEASE_TIP = "The updater saved this version as current at that time. Open Updates for the release and recovery options."
RECENT_CONFIRMED = "Changed and checked"
RECENT_WAS = "Was {value}"
RECENT_SHOWN = "Shown"
RECENT_GAP = {"apps": "I couldn’t read the Flatpak history.", "packages": "I couldn’t read the package log.",
              "settings": "Some settings records were unavailable.", "updates": "I couldn’t read the update record.",
              "partial": "A long log only covers its latest entries here."}

# A group of independently checked changes.
SET_MENU = "Movie, presentation or bedtime"
SET_CHOOSE = "What are you getting ready for?"
SET_NAMES = {"movie": "Movie Night", "present": "Presentation", "bed": "Bedtime"}
SET_LENGTH = {"movie": "How long is the movie?", "present": "How long will you present?", "bed": "How long should it stay quiet?"}
SET_COMMANDS = {"movie": "bro movie night", "present": "bro start presentation mode", "bed": "bro let me sleep"}
SET_FOR = "{command} for {length}"
SET_RESTORE = "bro put the room back"
SET_LABELS = {"awake.hold": "Screen", "screen.backlight": "Brightness", "screen.time": "Color",
              "notices.quiet": "Notices", "sound.set": "Film volume", "playback.move": "Film sound",
              "media.pause": "Background audio"}
SET_INTRO = {
    "movie": "I’ll keep the screen on in true colors.\nI’ll quiet notices and check the sound.",
    "present": "I’ll keep the screen bright and awake.\nI’ll use true colors and quiet notices.",
    "bed": "I’ll dim and warm the screen.\nI’ll quiet notices and let it sleep as usual.",
}
SET_RESULT = {"movie": "Ready until {end}.", "present": "Ready until {end}.", "bed": "Quiet until {end}."}
SET_WHICH_FILM = "Which app has the movie?"
SET_LEAVE_SOUND = "Leave the sound as it is"
SET_WHICH_SOUND = "Where should {app} play?"
SET_TIMED_NAME = "{name} · {length}"
SET_SOUND_UNTIL = "The sound goes back at {end}."
SET_CHECK = "bro show my checklist"
SET_START = "{name} for {length}"
SET_GO = "Set it up"
SET_AWAKE = "Stays on"
SET_LIGHT = "{old}% → {new}%"
SET_LEVEL = "{value}%"
SET_QUIET = "Priority alerts only"
SET_ALREADY_QUIET = "Already quiet"
SET_PAUSE = "Pause {app}"
SET_PAUSE_LINE = "Put back resumes this track."
SET_PAUSED = "{app} paused"
SET_EXISTING = "Kept your timer"
SET_UNAVAILABLE = "Unavailable"
SET_NO_PANEL = "Use the monitor controls"
SET_PLAY_FIRST = "Press play, then check sound"
SET_MOVIE_MUTED = "The player is muted"
SET_OUTPUT_MUTED = "The output is muted"
SET_MOVIE_PIN = "Kept your timed move"
SET_SOUND_UNAVAILABLE = "I can’t reach Mixer"
SET_CHARGE = "Plug in now. The battery has about {span} left."
SET_UNDO = "End {name}?"
SET_MANUAL = "I’ll keep any choices you’ve made since."
SET_RETURNING = "Putting things back"
SET_UNCONFIRMED = "I couldn’t confirm it"
SET_REFUSED = "Couldn’t change it"
SET_FAILURE = {"refused": SET_REFUSED, "unavailable": SET_UNAVAILABLE, "unknown": SET_UNCONFIRMED}
SET_BACK = "Restored"
SET_KEPT = "Kept your choice"
SET_RETURNED = "Back to your settings."
SET_SOME = "Partly set until {end}."
SET_ISSUE = {"refused": "I couldn’t change {steps}.", "unavailable": "I couldn’t reach the controls for {steps}.",
             "unknown": "I couldn’t confirm {steps}."}
SET_STILL_PAUSED = "Your music is still paused."
SET_NOT_SET = "Here’s what’s available."
SET_SOME_BACK = "Here’s what went back."
SET_NONE = "No checklist is running."
SET_DIFFERENT = "{name} is already running."
SET_RESUME = "Resume playback"
SET_RESUME_WHICH = "Which player should I resume?"
SET_RESUME_LINE = "I’ll check it’s still on the same track."
SET_PAUSE_MISSING = "I can’t find that player on this checklist."
SET_AUDIO_CHECK = "Check sound"
SET_NO_MOVE = "Kept your sound settings"
SET_START_OVER = "Let’s check those settings again."
SET_OLD = "I couldn’t confirm which settings to put back."


def join_names(items):
    return ", ".join(items[:-1]) + " and " + items[-1] if len(items) > 1 else items[0]


# Do it when I say it. Each line is heard across a room: the reason first, then the same few words every time,
# so “your hand” comes to mean Enter, a click or a held button without anyone looking up.
WAITS = {
    "unstated": "I’ll wait for your hand on that one.",
    "sends": "Once it’s sent, it’s sent. I’ll wait for your hand.",
    "no-return": "I couldn’t put that one back, so I’ll wait for your hand.",
    "copies": "That copies your files, so I’ll wait for your hand.",
    "starts-over": "Stop it and it starts over next time. I’ll wait for your hand.",
    "clipboard": "That replaces what you copied, so I’ll wait for your hand.",
    "microphone": "A microphone only turns on by your hand.",
    "aloud": "The whole room would hear your messages. I’ll wait for your hand.",
    "loud": "Past 100% gets loud. I’ll wait for your hand.",
    "lock": "That can keep the screen from locking, so I’ll wait for your hand.",
    "privacy": "That loosens your privacy, so I’ll wait for your hand.",
    "checks": "That skips a check on your copies, so I’ll wait for your hand.",
    "say-so": "That changes what I do on your word alone, so I’ll wait for your hand.",
    "several": "That clears several at once, so I’ll wait for your hand.",
    "ends-session": "That closes everything you have open. I’ll wait for your hand.",
    "held": "Something’s keeping me up, so I’ll wait for your hand.",
}
SAID_PRESS = "Enter does it."
SAID_KEYS = (" Press Enter.", " Enter starts it.")  # how a line ends when it names the key
SAID_ASK = "{title} Yes or no?"
SAID_YES_OR_NO = "Say “yes” or “no”."
SAID_UNDO = "“Put it back” undoes it."
SAID_MIC_OFF = "Microphone off. That’s the last I hear until you click it on Top Shelf."
SAID_ENOUGH = "We’re on a roll. Do this one too?"

# What a key would otherwise do.
DO_LABEL = "Playback or desktop"
DO_SOMETHING = "An app"
DO_ASK = {"pause": "Pause {app}?", "play": "Play {app}?", "open": "Open {app}?", "next": "Go to the next desktop?",
          "previous": "Go to the previous desktop?", "desk": "Go to desktop {number}?", "lock": "Lock the screen?",
          "sleep": "Go to sleep?", "held": "{apps} asked me to stay up. Sleep anyway?", "shot": "Take a picture of the screen?",
          "shutdown": "Shut down?", "reboot": "Restart?", "logout": "Sign out?",
          "phone-off": "Turn off Phone?"}  # Placeholder, and the two below. Fable writes his lines.
DO_BODY = {"shutdown": "Your apps close first.", "reboot": "Your apps close first.", "logout": "Your apps close first."}
DO_CONFIRM = {"pause": "Pause", "play": "Play", "open": "Open", "next": "Go", "previous": "Go", "desk": "Go", "lock": "Lock",
              "sleep": "Sleep", "shot": "Take it", "shutdown": "Shut down", "reboot": "Restart", "logout": "Sign out",
              "phone-off": "Turn off", "back": "Go back"}
DO_DONE = {"pause": "{app} is paused.", "play": "{app} is playing.", "open": "Opening {app}.", "desk": "Desktop {number}.",
           "next": "", "previous": "", "lock": "Locked.", "sleep": "Good night.", "shot": "Say cheese.",
           "shutdown": "Shutting down.", "reboot": "Restarting.", "logout": "Signing out.",
           "phone-off": "Phone is off."}
DO_BACK = "Go back to desktop {number}?"
DO_NOT_PLAYING = "Nothing’s playing."
DO_NOTHING_PAUSED = "Nothing’s paused."
DO_WHICH_PLAYER = "Which one?"
DO_PLAYER_CHANGED = "It moved on to something else."
DO_DESK_HERE = "You’re on desktop {number} already."
DO_DESK_EDGE = "There’s no desktop that way."
DO_NO_LOCK = "The lock screen didn’t come up."

# A controller answering a card.
SAID_HOLD = " Hold {button}."
PAD_MARKS = {"xbox": {"south": "A", "east": "B"}, "playstation": {"south": "cross", "east": "circle"},
             "nintendo": {"south": "B", "east": "A"}, "other": {"south": "", "east": ""}}
PAD_NAMES = {"xbox": "A", "playstation": "X", "nintendo": "A", "other": "the bottom button"}

# Wi-Fi, airplane mode and a drive to take out.
PLUGGED = "Wi-Fi or airplane mode"
WIFI_ASK = {"wifi-on": "Turn on Wi-Fi?", "wifi-off": "Turn off Wi-Fi?", "airplane-on": "Turn on airplane mode?",
            "airplane-off": "Turn off airplane mode?"}
WIFI_BODY = {"wifi-on": "It joins a network it knows without being asked.", "airplane-on": "Bluetooth has its own switch."}
WIFI_CONFIRM = {True: "Turn on", False: "Turn off"}
WIFI_DONE = {"wifi-on": "Wi-Fi is on.", "wifi-off": "Wi-Fi is off.", "airplane-on": "Airplane mode is on.",
             "airplane-off": "Airplane mode is off."}
WIFI_SAY = dict(WIFI_DONE, **{"wifi-off": "Wi-Fi is off. Say “turn on Wi-Fi” to get it back.",
                              "airplane-on": "Airplane mode is on. Say “airplane mode off” to land."})
EJECT = "Eject"
EJECT_ASK = "Eject {name}?"
EJECT_WHICH = "Which drive?"
EJECT_NONE = "No USB drive is plugged in."
EJECT_NO_SERVICE = "I can’t reach your drives right now. Eject it in Files."
EJECT_GONE = "That drive’s already gone."
EJECT_WRITING = "Still writing to {name}. Keep it plugged in."
EJECT_NOTICE = "You’ll get a notice when it’s safe to unplug."

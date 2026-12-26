-- lua topshelf/test/reminders.lua: times in the reminders file, and the words on a due card.
-- Every check runs twice: with Lua's os.time, and with Luau's, which reads a table as UTC.
local R = dofile("topshelf/plugin/lib/reminders.luau")
local real = os.time

local function utc(t)
  if not t then return real() end
  local y, m = t.year, t.month
  if m < 3 then y, m = y - 1, m + 12 end
  local days = 365 * y + y // 4 - y // 100 + y // 400 + (153 * (m - 3) + 2) // 5 + t.day - 719469
  return days * 86400 + (t.hour or 12) * 3600 + (t.min or 0) * 60 + (t.sec or 0)
end

for _, time in ipairs({ real, utc }) do
  os.time = time
  -- moments, whatever zone this runs in
  assert(R.epoch("1970-01-01T00:00:00+00:00") == 0)
  assert(R.epoch("2026-12-24T23:42:10-08:00") == 1798184530, R.epoch("2026-12-24T23:42:10-08:00"))
  assert(R.epoch("2028-02-29T12:00:00+05:30") == 1835418600, R.epoch("2028-02-29T12:00:00+05:30"))
  -- on the wall: what os.date reads back, on both sides of the clock change and at the end of a year
  for _, text in ipairs({ "2026-12-31 23:59", "2027-01-01 00:00", "2027-03-14 01:30", "2027-03-14 03:30", "2027-03-14 18:00",
    "2027-07-04 09:05", "2027-11-07 18:00", "2028-02-29 06:00" }) do
    assert(os.date("%Y-%m-%d %H:%M", R.epoch(text)) == text, text)
  end
  assert(R.epoch("someday") == nil and R.epoch(nil) == nil)

  local now = R.epoch("2026-12-24 20:00")
  assert(R.day(R.epoch("2026-12-24 06:00"), now) == "today")
  assert(R.day(R.epoch("2026-12-23 23:59"), now) == "yesterday")
  assert(R.day(R.epoch("2026-12-20 09:00"), now) == "Sunday")
  assert(R.day(R.epoch("2026-12-03 09:00"), now) == "December 3")
  assert(R.clock(R.epoch("2026-12-24 18:00")) == "6 PM" and R.clock(R.epoch("2026-12-24 00:00")) == "midnight")
  assert(R.clock(R.epoch("2026-12-24 09:05")) == "9:05 AM" and R.clock(R.epoch("2026-12-24 12:30")) == "12:30 PM")

  local items = R.read({ reminders = {
    { id = "a", what = "call Oz", at = "2026-12-24 18:00", due = "2026-12-24 18:00" },
    { id = "b", what = "bins", at = "2026-12-29 09:00", due = "2026-12-22 09:00", every = "Tuesday", late = true },
    { id = "c", what = "pizza", kind = "timer", at = "2026-12-24 20:10", length = 600 },
    { id = "d", what = "", kind = "timer", at = "2026-12-24 20:05", length = 300 },
    { id = "e", what = "quiet", at = "2026-12-24 19:00", due = "2026-12-24 19:00", held = 1798170000 },
    { id = "f", what = "", kind = "timer", due = "2026-12-24 19:55", at = "2026-12-24 19:55", length = 1500 },
    "junk", { id = 3 },
  } })
  assert(#items == 6)
  local due = R.due(items)
  assert(#due == 3 and due[1].id == "f" and due[2].id == "a" and due[3].id == "b", "newest first, quiet ones wait")
  assert(R.timer(items).id == "d")
  local card = R.card(due[2], now)
  assert(card.title == "Call Oz" and card.line == "6 PM")
  assert(R.card(due[3], now).line == "It was due Tuesday at 9 AM")
  card = R.card(due[1], now)
  assert(card.title == "Time’s up" and card.line == "25 minutes", card.line)
end
os.time = real

assert(#R.read(nil) == 0 and #R.read({ reminders = 3 }) == 0)
assert(R.countdown(599.6) == "9:59" and R.countdown(5) == "0:05" and R.countdown(-1) == "0:00")
assert(R.countdown(3900) == "1 h 05" and select(2, R.countdown(3900)) == 20000)
assert(R.span(5430) == "1 hour 30 minutes 30 seconds")
print("reminders: ok")

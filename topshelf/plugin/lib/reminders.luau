--!nonstrict
-- The bar's side of reminders/: reads the list bro remind keeps and says when something was due.
-- Written in the part Lua and Luau share, so topshelf/test/reminders.lua runs it without a shell.
local M = {}

local HOUR = { [0] = "midnight", [12] = "noon" }
local LOOK = {
  reminder = { glyph = "bell", color = "accent" },
  timer = { glyph = "hourglass", color = "accent2" },
  alarm = { glyph = "alarm", color = "warn" },
}

-- os.time reads a table as UTC in Luau and as local time in Lua. The difference to os.date is the zone either way.
function M.wall(y, mo, d, h, mi, s)
  local guess = os.time({ year = y, month = mo, day = d, hour = h, min = mi, sec = s })
  local at = guess
  for _ = 1, 2 do     -- once more when the zone's offset changes in between
    local seen = os.date("*t", at)
    seen.isdst = nil
    at = at + guess - os.time(seen)
  end
  return at
end

-- "2026-12-26 18:00" is on the wall; "2026-12-26T18:00:00-08:00" is a moment.
function M.epoch(text)
  local y, mo, d, h, mi, rest = string.match(text or "", "^(%d+)-(%d+)-(%d+)[ T](%d+):(%d+)(.*)$")
  if not y then return nil end
  local s = tonumber(string.match(rest, "^:(%d+)") or 0)
  y, mo, d, h, mi = tonumber(y), tonumber(mo), tonumber(d), tonumber(h), tonumber(mi)
  local sign, zh, zm = string.match(rest, "([+-])(%d%d):(%d%d)")
  if not sign then return M.wall(y, mo, d, h, mi, s) end
  local days = math.floor(365.25 * (y - (mo < 3 and 1 or 0))) + math.floor(30.6001 * ((mo < 3 and mo + 12 or mo) + 1)) + d
  local year = y - (mo < 3 and 1 or 0)
  days = days - math.floor(year / 100) + math.floor(year / 400) - 719591
  local shift = (tonumber(zh) * 60 + tonumber(zm)) * 60
  return days * 86400 + h * 3600 + mi * 60 + s - (sign == "+" and shift or -shift)
end

function M.read(saved)
  local out = {}
  for _, row in ipairs(type(saved) == "table" and type(saved.reminders) == "table" and saved.reminders or {}) do
    if type(row) == "table" and type(row.id) == "string" and type(row.what) == "string" then
      out[#out + 1] = {
        id = row.id, what = row.what, kind = LOOK[row.kind] and row.kind or "reminder", late = row.late == true,
        held = (tonumber(row.held) or 0) > 0, due = M.epoch(row.due), at = M.epoch(row.at), length = tonumber(row.length) or 0,
        repeats = type(row.every) == "string" and row.every ~= "",
      }
    end
  end
  return out
end

-- What rang and has no answer yet, the newest first.
function M.due(items)
  local out = {}
  for _, item in ipairs(items) do if item.due and not item.held then out[#out + 1] = item end end
  table.sort(out, function(a, b) return a.due > b.due end)
  return out
end

-- The timer that ends next.
function M.timer(items)
  local first
  for _, item in ipairs(items) do
    if item.kind == "timer" and not item.due and item.at and (not first or item.at < first.at) then first = item end
  end
  return first
end

function M.clock(at)
  local t = os.date("*t", at)
  if t.min == 0 and HOUR[t.hour] then return HOUR[t.hour] end
  local hour = t.hour % 12
  return (hour == 0 and 12 or hour) .. (t.min > 0 and string.format(":%02d", t.min) or "") .. (t.hour < 12 and " AM" or " PM")
end

function M.day(at, now)
  local function noon(x) local t = os.date("*t", x); return M.wall(t.year, t.month, t.day, 12, 0, 0) end
  local gap = math.floor((noon(at) - noon(now)) / 86400 + 0.5)
  if gap == 0 then return "today" elseif gap == -1 then return "yesterday" elseif gap == 1 then return "tomorrow" end
  if gap > -7 and gap < 7 then return os.date("%A", at) end
  return (string.gsub(os.date("%B %d", at), " 0", " "))
end

local function upper(text) return string.upper(string.sub(text, 1, 1)) .. string.sub(text, 2) end

function M.span(secs)
  local h, m, s = math.floor(secs / 3600), math.floor(secs % 3600 / 60), math.floor(secs % 60)
  local parts = {}
  local function add(n, word) if n > 0 then parts[#parts + 1] = n .. " " .. word .. (n == 1 and "" or "s") end end
  add(h, "hour"); add(m, "minute"); add(s, "second")
  return table.concat(parts, " ")
end

-- The words on the card: a small line above, and what it is about.
function M.card(item, now)
  local look = LOOK[item.kind]
  local title = upper(item.what)
  if title == "" then title = item.kind == "timer" and "Time’s up" or item.kind == "alarm" and "Alarm" or "Reminder" end
  local line
  if item.late then
    local day = M.day(item.due, now)
    line = "It was due " .. (day == "today" and "at " or day .. " at ") .. M.clock(item.due)
  elseif item.kind == "timer" and item.length > 0 then
    line = (item.what ~= "" and "Time’s up · " or "") .. M.span(item.length)
  else
    line = (item.kind == "alarm" and item.what ~= "" and "Alarm · " or "") .. M.clock(item.due)
  end
  return { glyph = look.glyph, color = look.color, title = title, line = line }
end

-- What the bar shows beside the hourglass, and how long that stays true.
function M.countdown(left)
  if left <= 0 then return "0:00", 1000 end
  if left < 3600 then return string.format("%d:%02d", math.floor(left / 60), math.floor(left % 60)), 1000 end
  local minutes = math.ceil(left / 60)
  return string.format("%d h %02d", math.floor(minutes / 60), minutes % 60), 20000
end

-- The shell may start with a PATH that leaves out the person's own programs.
function M.command(...)
  return { "sh", "-c", 'b=$(command -v bro || echo "$HOME/.local/bin/bro"); exec "$b" "$@"', "bro", "remind", ... }
end

return M

-- The clock on the bar as somebody typed it. core/lib/clock_form.py turns the example into tokens, with the names of
-- the days and months already in their language and capitals; this writes them for a moment (clockface.luau draws it).
--   'text   a|Sun|Mon…   b|Jan|Feb…   p|AM|PM   o|th|st|nd|rd   d -d m -m y Y H -H I -I M S V and a few rare codes
-- In the subset Luau and Lua share: core/test/t_clock_form.py runs it.
local M = {}

local function words(token)
  local out = {}
  for word in string.gmatch(token, "[^|]+") do table.insert(out, word) end
  return out
end

-- format(code) writes one date code in the shell's own time zone, as its native clock does. With `marked`, a digit of
-- the time has "\1" in front of it, and one of the seconds "\2".
function M.text(tokens, format, marked)
  local out = {}
  for _, token in ipairs(tokens or {}) do
    local what = string.sub(token, 1, 1)
    local list = what ~= "'" and string.find(token, "|", 1, true) and words(token) or nil
    if what == "'" then table.insert(out, string.sub(token, 2))
    elseif list and what == "a" then table.insert(out, list[tonumber(format("%w")) + 2])
    elseif list and what == "b" then table.insert(out, list[tonumber(format("%m")) + 1])
    elseif list and what == "p" then table.insert(out, list[tonumber(format("%H")) >= 12 and 3 or 2])
    elseif list and what == "o" then
      local day = tonumber(format("%d"))
      local last = day % 10
      if last > 3 or math.floor(day / 10) == 1 then last = 0 end
      table.insert(out, tostring(day) .. list[last + 2])
    else
      local value = format("%" .. string.sub(token, -1))
      if what == "-" then
        value = string.gsub(value, "^0+", "")
        if value == "" then value = "0" end
      end
      if marked and string.find("HIM", string.sub(token, -1), 1, true) then value = string.gsub(value, "%d", "\1%0") end
      if marked and token == "S" then value = string.gsub(value, "%d", "\2%0") end
      table.insert(out, value)
    end
  end
  return table.concat(out)
end

local function rgb(color)
  local r, g, b = string.match(color or "", "^#(%x%x)(%x%x)(%x%x)")
  if r then return tonumber(r, 16), tonumber(g, 16), tonumber(b, 16) end
end

-- The color of the dot that stands for PM: none in the morning, and after noon the Deck's, or the clock's own where the
-- Deck's would be lost on this bar. Business Casual's pale gray is 31 to 72 away from the shell's light bars, and no
-- other Deck's color comes nearer than 111.
function M.dot(color, format, bar, own)
  if tonumber(format("%H")) < 12 then return "" end
  local r, g, b = rgb(color)
  local x, y, z = rgb(bar)
  if r and x and (r - x) ^ 2 + (g - y) ^ 2 + (b - z) ^ 2 < 90 ^ 2 then return own end
  return color
end

function M.seconds(tokens)
  for _, token in ipairs(tokens or {}) do
    if token == "S" then return true end
  end
  return false
end

-- Milliseconds until the text can read differently.
function M.wait(seconds, now)
  local step = seconds and 1000 or 60000
  return step - now % step + 4
end

return M

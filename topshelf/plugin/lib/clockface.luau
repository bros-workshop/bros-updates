-- Draws the clock on the bar from what clocktext.luau wrote, for the clock widget and for Arcade's.
-- clocktext.luau puts "\1" in front of a digit of the time and "\2" in front of a digit of the seconds.
local M = {}

local function label(words, look)
  return ui.label({ text = words, fontSize = look.size, fontWeight = look.weight, fontFamily = look.family,
    baseline = "textFixedHeight", maxLines = 1 })
end

-- A text nobody sees, ten times over, once with every digit in the places `marks` names. It holds the width open.
local function widest(text, look, marks)
  local all = {}
  for digit = 0, 9 do table.insert(all, (string.gsub(string.gsub(text, marks .. "%d", tostring(digit)), "[\1\2]", ""))) end
  return ui.label({ text = table.concat(all, "\n"), fontSize = look.size, fontWeight = look.weight, fontFamily = look.family })
end

local function hidden(kids, gap)
  return ui.row({ height = 1, opacity = 0, gap = gap or 0 }, kids)
end

-- The line itself. The seconds stand in cells as wide as the font's widest digit, so nothing moves while they count.
-- A cell and a word each round up to a whole pixel: the row closes up to what the line measures as one text.
local function ink(text, look)
  local row = { height = look.height, align = "center" }
  if not string.find(text, "\2", 1, true) then return ui.row(row, { label((string.gsub(text, "\1", "")), look) }) end
  local kids, at = {}, 1
  while at <= #text do
    if string.byte(text, at) == 2 then
      table.insert(kids, ui.column({ gap = 0, align = "center", height = look.height }, {
        ui.row(row, { label(string.sub(text, at + 1, at + 1), look) }), hidden({ widest("\0020", look, "\2") }),
      }))
      at += 2
    else
      local stop = (string.find(text, "\2", at, true) or #text + 1) - 1
      table.insert(kids, label((string.gsub(string.sub(text, at, stop), "\1", "")), look))
      at = stop + 1
    end
  end
  return ui.column({ gap = 0, align = "stretch", height = look.height }, {
    ui.row({ gap = -200, justify = "space_between", align = "center", height = look.height }, kids),
    hidden({ widest(text, look, "\2") }),
  })
end

-- On one line. It is as wide as it ever gets with these words, so its neighbors stay put from minute to minute.
function M.line(text, look)
  look.height = look.size * 1.4
  return ui.column({ gap = 0, align = "center", height = look.height }, { ink(text, look), hidden({ widest(text, look, "[\1\2]") }) })
end

-- Two lines: the time, and the rest small and centered under it. A row is as high as the capitals in it, so the pair
-- is centered on what is seen. `mark` is the height of the whole, from the top of the digits to the foot of the date.
local CAPS = 0.727
function M.stack(top, half, under, mark, family)
  local function look(tall, weight) return { size = tall / CAPS, height = tall, weight = weight, family = family } end
  if string.upper(under) == under and string.lower(under) ~= under and not family then
    local letters = {}      -- capitals stand a hair apart
    for _, code in utf8.codes(under) do table.insert(letters, utf8.char(code)) end
    under = table.concat(letters, "\u{200A}")
  end
  local small = mark * 0.27
  local rows = { ui.row({ height = if mark > 29 then 1 else 2 }, {}) }      -- a low bar has its middle under the shell's
  if top ~= "" then
    local big, side = look(if under == "" then mark * 0.8 else mark * 0.6, "bold"), look(small, "bold")
    local time, room = { ink(top, big) }, { widest(top, big, "[\1\2]") }
    if half ~= "" then table.insert(time, ink(half, side)); table.insert(room, label(half, side)) end
    table.insert(rows, ui.row({ gap = small * 0.4, align = "start" }, time))
    if under ~= "" then table.insert(rows, ui.row({ height = mark * 0.13 }, {})) end
    table.insert(rows, hidden(room, small * 0.4))
  end
  if under ~= "" then table.insert(rows, ink(under, look(if top == "" then mark * 0.48 else small, "semibold"))) end
  return ui.column({ gap = 0, align = "center" }, rows)
end

return M

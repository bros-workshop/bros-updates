-- Pixel art uses hard scissor edges, never a filtered texture. The renderer
-- rounds each clip edge in the actual output buffer, even at odd bar heights.
local battery = require("./battery.luau")
local M = {}
local art = {
  hearts = { ".eee.eee.", "ehwhhhhhe", "ewhhhhhhE", "EhhhhhhhE", ".EhhhhhE.", "..EhhhE..", "...EhE...", "....E...." },
  coins = { "..eeee..", ".ewhhhe.", "ehhwwhhe", "ehhwwhhe", "ehhwwhhe", "ehhwwhhe", ".EhhhhE.", "..EEEE.." },
  ammo = { ".e.", ".e.", "ehe", "whe", "whe", "whe", "...", "EEE" },
  low = { "ee","ee","ee","ee","ee","..","ee","ee" },
  charge = { "..eee","..ee.",".ee..","eeeee","..ee.",".ee..",".e..." },
}
local palette = {
  hearts = { e="#ff92ac", E="#ba254f", h="#ff517b", w="#ffd2d9" },
  coins = { e="#ffdc64", E="#d67a21", h="#f09a23", w="#fff2ad" },
  ammo = { e="#a4e958", E="#a4e958", h="#a4e958", w="#e3ff9d" },
  low = { e="#ff7161" }, charge = { e="#ffda64" },
}
local empty = { e="#8d7892", E="#8d7892", h="#392e44", w="#392e44" }
local warning = { e="#ff9080", E="#ce3935", h="#ff504c", w="#ffd2d9" }

-- Flex rounds sibling origins in logical pixels. Lay out every sprite on
-- an integer grid first, then apply one transform to the entire grid.
function M.grid(display, bar)
  local step, size = battery.grid(display * bar, 1.35, 1.6)
  local base = 2 / bar
  return { step = step, base = base, inset = 0.49 / size }
end

local function frame(grid, rows, columns)
  local w, h = grid.base * columns, grid.base * #rows
  local fw, fh = grid.step * columns, grid.step * #rows
  return ui.row({ width = fw, height = fh, align = "start" }, {
    ui.column({ gap = 0, align = "start", minWidth = w, minHeight = h, width = w, height = h,
      scale = grid.step / grid.base, translateX = (fw - w) / 2, translateY = (fh - h) / 2 }, rows),
  })
end

-- Scissors round outward. Inset each side by just under half a physical
-- pixel and keep all antialiasing of the solid child outside the scissor.
local function run(grid, length, color)
  local w, h = grid.base * length, grid.base
  if not color then return ui.row({ width = w, height = h }, {}) end
  return ui.row({ width = w, height = h, clip = true, align = "start",
    scaleX = 1 - 2 * grid.inset / length, scaleY = 1 - 2 * grid.inset }, {
    ui.column({ width = w + 6, height = h + 6, minWidth = w + 6, minHeight = h + 6,
      translateX = -3, translateY = -3, scale = 1 / (1 - 2 * grid.inset), radius = 0, fill = color }, {}),
  })
end

function M.sprite(name, fraction, low, grid)
  local rows = {}
  local glyph = art[name]
  local ink = if low then warning else palette[name]
  local lit = math.round(#glyph[1] * fraction)
  for y, row in ipairs(glyph) do
    local parts, first, prev = {}, 1, nil
    for x = 1, #row + 1 do
      local key = string.sub(row, x, x)
      local color = (if x <= lit then ink else empty)[key]
      if x == #row + 1 or color ~= prev then
        if x > first then table.insert(parts, run(grid, x - first, prev)) end
        first, prev = x, color
      end
    end
    rows[y] = ui.row({ gap = 0 }, parts)
  end
  return frame(grid, rows, #glyph[1])
end

function M.boost(cap, low, grid)
  local rows = {}
  for y = 1, 8 do
    local width = 46 - math.floor((y - 1) / 2)
    local edge = "#8993b3"
    if y == 1 or y == 8 then
      rows[y] = run(grid, width, edge)
    else
      local n = math.min(width - 2, battery.steps(cap, 44))
      local parts = { run(grid, 1, edge) }
      local c = if low then "#ff635c" elseif y == 2 then "#b2ffea" else "#51edd0"
      if n > 0 then table.insert(parts, run(grid, n, c)) end
      if n < width - 2 then table.insert(parts, run(grid, width - 2 - n, "#282b42")) end
      table.insert(parts, run(grid, 1, edge))
      rows[y] = ui.row({ gap = 0 }, parts)
    end
  end
  return frame(grid, rows, 46)
end
return M

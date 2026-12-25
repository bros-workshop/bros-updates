--!nonstrict
-- What is left of this week's Claude and Codex allowance, from the same files as T3 Code's
-- usage page. The tick is how much of the week is left: a line that stops short of its tick
-- is being spent faster than the week. Without T3 Code there is nothing to show, so it stays off the bar.
-- T3 Code drops its numbers when a check fails at launch, so the last good ones are kept here as well.
local core = require("./lib/core.luau")
local CACHE = noctalia.getenv("HOME") .. "/.t3/caches/"
local KEPT = core.stateDir() .. "/topshelf"
local PLANS = {
  { id = "claude", file = CACHE .. "claudeAgent.json", name = "Claude", color = "#ee9270" },
  { id = "codex", file = CACHE .. "codex.json", name = "Codex", color = "#a9b8ff" },
}
local drawn

local function seconds(iso)
  local y, mo, d, h, mi, s = string.match(iso or "", "^(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)")
  -- Luau reads this table as UTC, like the file.
  return y and os.time({ year = tonumber(y), month = tonumber(mo), day = tonumber(d),
    hour = tonumber(h), min = tonumber(mi), sec = tonumber(s) })
end
local function clock(at)
  return (string.gsub(os.date("%a %I:%M %p", at), " 0", " "))
end

local function decode(path)
  local ok, data = pcall(noctalia.json.decode, noctalia.readFile(path) or "")
  return if ok and type(data) == "table" then data else nil
end
local function numbers(weeks)
  local out = {}
  for i, w in ipairs(weeks) do out[i] = string.format("%s %s %s", w.id, tostring(w.left), tostring(w.resets)) end
  return table.concat(out, "|")
end

local function read(plan)
  local info = noctalia.fileInfo(plan.file)
  if not info then
    plan.mtime, plan.weeks = nil, nil
    return
  end
  if info.mtime == plan.mtime then return end
  local data = decode(plan.file)
  if not data then return end
  -- No limits at all is what a launch check that timed out leaves behind.
  local limits = if type(data.usageLimits) == "table" then data.usageLimits else { unavailable = {} }
  local failed = limits.unavailable ~= nil and limits.unavailable.reason ~= "unsupported"
  local kept = plan.kept or decode(KEPT .. "/usage-" .. plan.id .. ".json") or {}
  local weeks, at = {}, {}
  -- After a failed check the file can still gain single windows from a running chat: those replace the kept ones.
  for _, w in ipairs(if failed then kept else {}) do
    weeks[#weeks + 1] = w
    at[w.id] = #weeks
  end
  for _, w in ipairs(limits.windows or {}) do
    if w.kind == "weekly" and type(w.usedPercent) == "number" then
      local id = w.id or w.label
      weeks[at[id] or #weeks + 1] = { id = id, label = w.label, left = math.clamp(100 - w.usedPercent, 0, 100),
        resets = seconds(w.resetsAt), length = (w.windowDurationMins or 10080) * 60, read = seconds(limits.checkedAt) }
    end
  end
  if numbers(weeks) ~= numbers(kept) then
    noctalia.mkdirAll(KEPT)
    noctalia.writeFile(KEPT .. "/usage-" .. plan.id .. ".json", noctalia.json.encode(weeks))
  end
  plan.mtime, plan.kept, plan.weeks, plan.failed = info.mtime, weeks, weeks, failed
  local auth = if type(data.auth) == "table" then data.auth.status else nil
  if data.installed == false or auth == "unauthenticated" then
    plan.weeks = nil
  elseif #weeks == 0 and failed and data.installed and auth == "authenticated" then
    plan.weeks = { {} }
  end
end

local function draw()
  local now, rows, tips, key = os.time(), {}, {}, {}
  for _, plan in ipairs(PLANS) do
    local facts, line = {}, ""   -- when the weeks above reset and were read: said once for weeks that share it
    local function sayFacts()
      for _, fact in ipairs(facts) do tips[#tips + 1] = fact end
    end
    for i, week in ipairs(plan.weeks or {}) do
      local current = week.resets and now < week.resets
      local left = week.left
      -- A number from before the reset says nothing about the new week. One read after it, still with the old
      -- reset time, does: the new week has not begun.
      if week.resets and not current then left = if (week.read or 0) >= week.resets then 100 else nil end
      local text = if left then string.format("%d%%", math.round(left)) else "–"
      if i == 1 then
        local tick = if current then math.clamp((week.resets - now) / week.length, 0, 1) else nil
        rows[#rows + 1] = ui.row({ key = plan.id, gap = 4, align = "center", height = 12 }, {
          ui.image({ path = "assets/usage/" .. plan.id .. ".svg", width = 9, height = 9 }),
          ui.progress({ width = 42, height = 3, radius = 1.5, progress = (left or 0) / 100, fill = plan.color,
            track = "on_surface/0.16", marker = tick, markerColor = "on_surface/0.75" }),
          ui.row({ width = 25, justify = "end", align = "center" }, {
            ui.label({ text = text, fontSize = 8.5, fontWeight = "medium", shadow = not core.darkText(),
              color = if left and left <= 10 then "error" else "on_surface" }),
          }),
        })
        key[#key + 1] = tostring(math.round((tick or 0) * 42))
      end
      local own = {}
      if week.resets and (current or not left) then
        own[1] = { if current then "Resets" else "Reset", clock(week.resets) }
      end
      if left and plan.failed and week.read then
        own[#own + 1] = { "As of", (string.gsub(clock(week.read), "^" .. os.date("%a "), "")) }
      end
      local ownLine = if own[1] then own[1][2] .. (if own[2] then own[2][2] else "") else ""
      if ownLine ~= line then sayFacts() end
      facts, line = own, ownLine
      -- A tooltip line has room for about 20 letters beside the name.
      tips[#tips + 1] = { plan.name .. (if i > 1 then string.gsub(week.label, "^Weekly", "") else ""),
        if left then text .. " left" elseif week.resets then "not read since reset" else "T3 Code could not" }
      if not left and not week.resets then tips[#tips + 1] = { "", "read this yet" } end
    end
    sayFacts()
  end
  for _, tip in ipairs(tips) do key[#key + 1] = tip[1] .. " " .. tip[2] end
  if #rows > 0 then key[#key + 1] = tostring(core.darkText()) end
  local signature = table.concat(key, "|")
  if signature == drawn then return end
  drawn = signature
  barWidget.setVisible(#rows > 0)
  barWidget.render(ui.column({ gap = 1, paddingH = 2, align = "start", justify = "center" }, rows))
  barWidget.setTooltip(tips)
end

function update()
  for _, plan in ipairs(PLANS) do read(plan) end
  draw()
  noctalia.setUpdateInterval(if drawn == "" then 60000 else 10000)
end
function onMiddleClick() noctalia.togglePanel("hyprbro/topshelf:customize") end

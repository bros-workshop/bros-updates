--!nonstrict
-- HyprBro Customize: the settings GUI (house style). Every HyprBro component can add a page: a JSON file following
-- the page contract (topshelf/REQUESTS.md "HyprBro Customize page contract") installed to
-- ~/.local/share/hyprbro/customize/<id>.json. Top Shelf ships its own page and fallback pages for components that
-- haven't shipped theirs yet (assets/customize/*.json: Decks, Cube, Effects); an installed page with the same id wins.
--
-- Option types: choice (chips; tiles when every choice previews an image or `layout = "tiles"`), toggle, multi,
-- pool (a set of toggle chips, "shuffle among the selected", opt-in choices), order, number, text, map (per-app
-- rules). Option extras: `choices_from` (choices from a command's JSON), `set` (an argv of its own), `try = false`,
-- `tiles = { size = "large", per_view = N }`, dotted keys. Choice extras: `pick` (BrOS's pick: the rainbow star),
-- `opt_in` (pool: off unless chosen, marked). Actions may set `close_panel` when they open a separate window.
-- Page extras: `try` (argv; a play button per choice tries it: the panel
-- hides while the preview runs and comes back where it was), `try_peek_ms`.
--
-- Robustness (Noctalia gives each callback 25 ms of CPU and disables an entry after 3 overruns in a row or 5 errors
-- a minute): the page model is built by bin/customize-model.py off the callbacks (an index of the pages, then one
-- section at a time with its values resolved, dynamic choices separately), cached by file mtime; option rows are
-- memoized and a first build of a big section is spread over frames; every handler runs guarded (lib/house.luau
-- M.guard) and a failure rebuilds the section and shows a note instead of reaching Noctalia. Pulse re-enables this
-- entry through lib/heal/customize.luau if Noctalia disables it anyway.
local core = require("./lib/core.luau")
local H = require("./lib/house.luau")
local sys = require("./lib/sys.luau")
local openEnded = require("./lib/open_ended.luau")
local _heal = require("./lib/heal/customize.luau")

local ID = "hyprbro/topshelf:customize"
local W = 492   -- panel width 520 - 2 x Noctalia's panel padding (14, Style::panelPadding)
-- inside the scroll body: Noctalia's viewport padding (2 x 4) and, when the page overflows, the thumb's gutter (~11)
local CW = W - 20
-- what an option's control gets: the section card's sides (2 x 10) and padding (2 x 2), the cursor rail and its gap
local OW = CW - 24 - 8
local HELPER = noctalia.pluginDir() .. "/bin/customize-model.py"
local PICKER = noctalia.pluginDir() .. "/bin/customize-picker.py"
local open = false
local st = {
  index = nil, indexSig = nil, indexBusy = false, indexErr = nil,
  page = 1, pageId = nil, section = 1,
  models = {}, loading = {},          -- section models by "file#n" (+ in-flight loads)
  choices = {}, dyn = {},             -- dynamic choices by "file#n:key" and their state (loading/done/error)
  override = {},                      -- optimistic values by "pageId:key" until the setter's result is read back
  busy = 0, note = nil, tilePage = {}, text = {}, mapNew = {}, apps = nil, railOff = {}, railSel = {},
  -- scrolling: the keyboard cursor (0 = the top, i = option i of the section), whether the keys were used (shows
  -- the cursor), the reveal request, the bottom-jump counter, what the body last reported (nil = not yet)
  cursor = 0, kbd = false, reveal = "", topFlip = 0, bottomRev = nil, off = 0, maxOff = nil,
  -- containment: recent trips, lean mode after a budget overrun, safe mode after repeated trips, rows still to build
  trips = {}, lean = false, safe = false, pending = false,
  picks = {}, activeTry = {}, textRevision = {}, expanded = {}, facts = {}, textError = {}, dirtyText = {},
  preview = nil,                      -- a running try: { gen, idx, kbd, started }
}
local queue = {}
local render

local function nowMs() return noctalia.nowMs() end
local function bro(argv)
  -- `bro` may not be on Noctalia's PATH: resolve it like the power button does
  if argv[1] ~= "bro" then return argv end
  local args = { "sh", "-c", 'b=$(command -v bro || echo "$HOME/.local/bin/bro"); exec "$b" "$@"', "bro" }
  for i = 2, #argv do
    -- the pet's page says `bro bruddy ...`, from before that was the guide's name (core/lib/product_names.py page_argv)
    table.insert(args, if i == 2 and argv[2] == "bruddy" then "desktop-pet" else argv[i])
  end
  return args
end

local function fill(tmpl, key, json, value)
  local out = {}
  for _, a in ipairs(if type(tmpl) == "table" then tmpl else {}) do
    local s = string.gsub(tostring(a), "{(%a+)}", function(name)
      if name == "key" then return key or "" end
      if name == "json" then return json or "" end
      if name == "value" then return value or "" end
      return nil
    end)
    table.insert(out, s)
  end
  return out
end

local function list(t) return if type(t) == "table" then t else {} end
local function decode(raw)
  local ok, v = pcall(noctalia.json.decode, raw or "")
  if ok and type(v) == "table" then return v end
  return nil
end
local function encode(v)
  local ok, s = pcall(noctalia.json.encode, v)
  return if ok then s else tostring(v)
end

-- ------------------------------------------------------------------------------------------------ the page model
local function curPage() return list(st.index)[st.page] end
local function modelKey(pg, n) return if pg then pg.file .. "#" .. tostring(n or st.section) else "" end
local function curModel()
  local pg = curPage()
  if pg == nil then return nil end
  local m = st.models[modelKey(pg)]
  if m and m.mtime == pg.mtime then return m end
  return nil
end
-- the model on screen: the current one, or the last copy shown while a fresh one loads (stale-while-loading)
local function shownModel()
  local m = curModel()
  if m then return m end
  local pg = curPage()
  local stale = pg and st.models[modelKey(pg)]
  return if stale and not stale.error and stale.section then stale else nil
end
local function sectionHidden(m)
  return m and m.section.collapsed == true and not st.expanded[m.key]
end

local function sectionOptions(m)
  return if m and not sectionHidden(m) then m.section.options else {}
end

local function stateDir() return noctalia.expandPath(noctalia.getConfig("state_dir") or "~/.local/state/hyprbro") end

-- Follow the current Fit job only while its row is open. A still version is
-- enough to clear the drawing line, but the finished set can still fail.
local function refreshCursorProgress()
  local pg = open and curPage()
  local message, failed, waiting = "", false, false
  if pg and pg.id == "fit" and st.section == 1 then
    local dir = stateDir() .. "/fit/"
    local job, title = string.match(noctalia.readFile(dir .. "cursor-progress") or "", "^(cursor%-job%.%w+)\n([^\n]+)\n$")
    if job then
      local path = dir .. job
      local status = noctalia.readFile(path)
      if status == "failed\n" then
        message, failed = "Couldn't finish drawing " .. title .. ".", true
      elseif noctalia.fileExists(path) then
        waiting = true
        if status ~= "shown\n" then message = "Drawing " .. title .. "…" end
      end
    end
  end
  noctalia.setUpdateInterval(if waiting then 400 else 3600000)
  local changed = st.cursorMessage ~= message or st.cursorFailed ~= failed
  st.cursorMessage, st.cursorFailed = message, failed
  return changed
end

function update()
  if open then
    H.guard("cursor progress", function()
      if refreshCursorProgress() then render() end
    end)
  end
end

local ensureSection
local function requestIndex()
  if st.indexBusy then return end
  st.indexBusy = true
  local dataDir = noctalia.getenv("XDG_DATA_HOME")
  if not dataDir or dataDir == "" then dataDir = noctalia.expandPath("~/.local/share") end
  local ok = noctalia.runAsync({ "python3", "-I", HELPER, "index", "--assets", noctalia.pluginDir() .. "/assets/customize",
    "--installed", dataDir .. "/hyprbro/customize" }, H.guarded("index", function(r)
    st.indexBusy = false
    local d = decode(r.stdout)
    if d == nil or d.error or type(d.pages) ~= "table" then
      st.indexErr = (d and d.error) or "couldn't list the pages (python3 missing?)"
      if open then render() end
      return
    end
    st.indexErr = nil
    st.index, st.indexSig = d.pages, d.sig
    -- keep the page the user was on (by id) across a refresh; select a page asked for before the index was here
    local at = nil
    for i, p in ipairs(st.index) do if p.id == st.pageId then at = i end end
    if at == nil and st.openPageRequest then st.note = "no Customize page called " .. st.openPageRequest end
    st.openPageRequest = nil
    st.page = at or 1
    st.pageId = (st.index[st.page] or {}).id
    if open then ensureSection(); refreshCursorProgress(); render() end
  end))
  if not ok then st.indexBusy = false; st.indexErr = "couldn't start the page helper" end
end

local requestChoices
local function attachChoices(m)
  for _, opt in ipairs(list(m and m.section and m.section.options)) do
    if type(opt.choices_from) == "table" then
      local c = st.choices[m.key .. ":" .. tostring(opt.key)]
      if c then opt.choices, opt._current = c.list, c.current end
    end
  end
end

local function syncPicks()
  noctalia.runAsync({ "python3", "-I", HELPER, "picks" }, H.guarded("picks", function(r)
    local d = decode(r.stdout)
    st.picks = list(d and d.picks)
    if open then render() end
  end))
end

local function requestFacts(m)
  if type(m.store.get) ~= "table" or st.facts[m.file] then return end
  local facts = {}
  st.facts[m.file] = facts
  local started = noctalia.runAsync({ "python3", "-I", HELPER, "facts", "--file", m.file },
    H.guarded("value provider", function(r)
      if st.facts[m.file] ~= facts then return end
      local data = decode(r.stdout)
      facts.values = data and data.values
      facts.error = (data and data.error) or (not facts.values and "Couldn't read current values")
      local pg = curPage()
      if open and pg and pg.file == m.file then render() end
    end))
  if not started then facts.error = "Couldn't start the value provider" end
end

local function loadSection(pg, n, quiet)
  local k = modelKey(pg, n)
  if st.loading[k] then return end
  st.loading[k] = true
  local revision = st.applyRevision
  local tryGen = st.previewGen
  local ok = noctalia.runAsync({ "python3", "-I", HELPER, "section", "--file", pg.file, "--section", tostring(n),
    "--state", stateDir() }, H.guarded("section", function(r)
    st.loading[k] = nil
    local d = decode(r.stdout)
    if d == nil or d.error or type(d.section) ~= "table" then
      st.models[k] = { key = k, mtime = pg.mtime, error = (d and d.error) or "couldn't read this page", section = { title = "", options = {} },
        store = {}, machine = {} }
    else
      if type(d.after_try) == "table" and d.after_try.status and not st.preview and st.busy == 0 then
        if revision == st.applyRevision and tryGen == st.previewGen then
          st.activeTry[pg.id] = d.preview_active == true
        elseif open and modelKey(curPage()) == k then
          loadSection(pg, n, true)
        end
      end
      d.key, d.mtime = k, pg.mtime
      d.section.options = list(d.section.options)
      d.store = if type(d.store) == "table" then d.store else {}
      st.models[k] = d
      requestFacts(d)
      -- the setter's results are in: optimistic values of this page are replaced by what the files say
      if #queue == 0 and st.busy == 0 then
        for ok2 in pairs(st.override) do if string.sub(ok2, 1, #pg.id + 1) == pg.id .. ":" then st.override[ok2] = nil end end
      end
      attachChoices(d)
      for _, opt in ipairs(d.section.options) do
        if type(opt.choices_from) == "table" then requestChoices(d, opt) end
      end
    end
    if open then render() end
  end))
  if not ok then st.loading[k] = nil end
end

requestChoices = function(m, opt, force)
  local k = m.key .. ":" .. tostring(opt.key)
  if not force and (st.dyn[k] == "loading" or st.dyn[k] == "done") then return end
  st.dyn[k] = "loading"
  st.choiceGeneration = st.choiceGeneration or {}
  local generation = (st.choiceGeneration[k] or 0) + 1
  st.choiceGeneration[k] = generation
  local file, n = string.match(m.key, "^(.*)#(%d+)$")
  local ok = noctalia.runAsync({ "python3", "-I", HELPER, "choices", "--file", file, "--section", n, "--key", tostring(opt.key) },
    H.guarded("choices", function(r)
      if st.choiceGeneration[k] ~= generation then return end
      local d = decode(r.stdout)
      if d == nil or d.error then
        st.dyn[k] = "error"
        st.choices[k] = { list = {}, current = nil, error = (d and d.error) or "couldn't load the choices" }
      else
        st.dyn[k] = "done"
        st.choices[k] = { list = list(d.choices), current = d.current }
      end
      local cur = st.models[m.key]
      if cur then attachChoices(cur) end
      if open then render() end
    end))
  if not ok then st.dyn[k] = "error" end
end

-- the current section: loaded once per open (values change behind our back), cached by the page file's mtime
ensureSection = function(force)
  local pg = curPage()
  if pg == nil then return end
  local n = math.clamp(st.section, 1, math.max(1, #list(pg.sections)))
  st.section = n
  local k = modelKey(pg, n)
  local m = st.models[k]
  if force or m == nil or m.mtime ~= pg.mtime or m.stale then
    if m then m.stale = true end
    loadSection(pg, n)
  end
end

local function value(opt)
  local pg = curPage()
  local o = pg and st.override[pg.id .. ":" .. tostring(opt.key)]
  if o then
    if o.unset then
      if opt._hd then return opt._dv, "deck" end
      return opt.default, "default"
    end
    return o.v, o.from
  end
  local facts = pg and st.facts[pg.file]
  local entry = facts and facts.values and facts.values[opt.key]
  if entry then return entry.value, "now" end
  if opt._hl then return opt._lv, "this machine" end
  if opt._current ~= nil then return opt._current, "now" end
  if opt._hd then return opt._dv, "deck" end
  return opt.default, "default"
end
local function choicesOf(opt) return list(opt.choices) end

local function pickValue(opt)
  return st.picks[opt._pick_key]
end

local function isPick(opt, v)
  local pick = pickValue(opt)
  if type(pick) ~= "table" then return pick ~= nil and pick == v end
  return table.find(pick, v) ~= nil
end

-- Only one preview request can be running. Coalesce slider and text events to the newest draft.
local function sendLive(live)
  if st.live ~= live or live.busy or not live.pending then return end
  local draft = live.pending
  live.pending, live.busy = nil, true
  local argv = table.clone(live.argv)
  table.insert(argv, live.id)
  table.insert(argv, draft.key)
  table.insert(argv, draft.json)
  if draft.replay then table.insert(argv, "--replay") end
  local ok = noctalia.runAsync(bro(argv), H.guarded("live preview", function(r)
    if st.live ~= live then return end
    live.busy = false
    local data = decode(r.stdout)
    if data and data.ok and type(data.image) == "string" then
      live.image = data.image
      live.frames = if not live.pending then list(data.frames) else {}
      live.frame, live.next = 1, nowMs() + 45
      if #live.frames > 0 then
        live.image = live.frames[1]
        panel.setNeedsFrameTick(true)
      end
    elseif not live.image then
      live.note = (data and data.error) or "Live preview unavailable"
    end
    if open then render() end
    sendLive(live)
  end))
  if not ok then live.busy, live.note = false, "Live preview unavailable" end
end

local function liveDraft(key, value, replay)
  local live = st.live
  if not live then return end
  live.frames = {}
  live.pending = { key = key, json = encode(value), replay = replay }
  sendLive(live)
end

local function stopLive()
  local live = st.live
  if not live then return end
  st.live = nil
  local argv = table.clone(live.argv)
  table.insert(argv, live.id)
  table.insert(argv, "--close")
  noctalia.runAsync(bro(argv), H.guarded("close live preview", function() end))
end

-- ------------------------------------------------------------------------------------------------ apply
-- one change at a time (each rebuilds something); argv templates, no shell; the setter's own error line is shown
local function errLine(r, fallback)
  local line = nil
  for l in string.gmatch((r.stderr or "") .. "\n" .. (r.stdout or ""), "[^\n]+") do
    if noctalia.string.trim(l) ~= "" then line = noctalia.string.trim(l) end
    if line and r.stderr and r.stderr ~= "" then break end
  end
  return line or fallback
end

-- Noctalia stops a command (SIGTERM, "exit 143") after 5 s unless told otherwise, and 60 s is the longest it
-- allows. A setter that applies a whole deck needs more than the default on a busy laptop. Anything slower
-- still has to hand its work to a process of its own (fit/lib/cursor-finish does).
local APPLY_LIMIT_MS = 60000

local function runNext()
  if st.busy > 0 or #queue == 0 then return end
  local job = table.remove(queue, 1)
  st.busy = 1
  local argv = bro(job.argv)
  if sys.TEST then noctalia.log("topshelf customize runs: " .. encode(argv)) end
  -- in the test bed this runs for real: HOME is the bed's sandbox (its bro shim keeps everything there)
  local ok = noctalia.runAsync(argv, H.guarded("apply", function(r)
    st.busy = 0
    st.applyRevision = (st.applyRevision or 0) + 1
    if r.timedOut then
      st.note = "couldn't apply " .. tostring(job.key) .. ": it was still working after a minute and was stopped"
    elseif r.exitCode ~= 0 then
      st.note = errLine(r, "couldn't apply " .. tostring(job.key) .. " (exit " .. tostring(r.exitCode) .. ")")
    else
      if job.action then
        local line = string.match(r.stdout or "", "^%s*([^\r\n]+)")
        st.note = line and string.sub(line, 1, 180) or nil
      end
      if job.done then job.done() end
    end
    if job.file then st.facts[job.file] = nil end
    -- Imports update the library even when only some of the supplied files were valid.
    if job.libraryPage then
      for n in ipairs(list(job.libraryPage.sections)) do
        local model = st.models[modelKey(job.libraryPage, n)]
        if model and model ~= curModel() then
          for _, opt in ipairs(model.section.options) do
            if type(opt.choices_from) == "table" then requestChoices(model, opt, true) end
          end
        end
      end
    end
    -- read the files back (deck pages: the resolved deck changed; dynamic choices may have too)
    local m = curModel()
    if m then
      for _, o in ipairs(m.section.options) do
        if type(o.choices_from) == "table" then st.dyn[m.key .. ":" .. tostring(o.key)] = nil; requestChoices(m, o, true) end
      end
    end
    if #queue == 0 then ensureSection(true) end
    if open then
      refreshCursorProgress()
      render()
    end
    runNext()
  end), APPLY_LIMIT_MS)
  if not ok then
    st.busy = 0
    st.note = "couldn't run " .. tostring(argv[1])
    render()
    runNext()
  end
end

local function requireConfirmation(opt, argv, apply)
  local prompt = opt.confirm
  if not prompt and argv and table.find(argv, "--confirm") then
    prompt = tostring(opt.label or "Run this action") .. "?"
  end
  if not prompt then apply(); return end
  if st.confirm then return end
  st.confirm = { text = if type(prompt) == "string" then prompt else "Apply this change?", apply = apply }
  render()
end

-- `bro studio` opens whichever window has the page or the setting.
local function openStudio(pg, key)
  if noctalia.runAsync(bro({ "bro", "studio", pg.id, key })) then panel.close()
  else st.note = "Couldn't open the settings window"; render() end
end
local function windowName(pg) return if pg.window == "toggles" then "Toggles" else "Studio" end
-- These saves ask for a password and then work for about a minute, longer than a command may run here. The settings window waits.
local STUDIO_SAVES = { boot = true, password = true }

local function set(opt, v, explicitNull, confirmed)
  local pg, m = curPage(), shownModel()
  if pg == nil or m == nil or st.preview or st.dialog or st.confirm or opt.type == "readonly" then return end
  st.activeOption = opt._idx
  if STUDIO_SAVES[pg.id] then openStudio(pg, opt.key); return end
  if not confirmed and opt.confirm then
    requireConfirmation(opt, nil, function() set(opt, v, explicitNull, true) end)
    return
  end
  st.note = nil
  if v ~= nil or explicitNull then liveDraft(opt.key, v, true) end
  local store = m.store
  local payload = if v == nil then "null"
    elseif type(v) == "table" and next(v) == nil then
      (if opt.type == "multi" or opt.type == "order" or opt.type == "pool" then "[]" else "{}")
    else encode(v)
  if opt.set then
    table.insert(queue, { argv = fill(opt.set, opt.key, payload, tostring(v)), key = opt.key, file = pg.file })
    st.override[pg.id .. ":" .. opt.key] = { v = v, from = "now" }
  elseif v == nil and not explicitNull then
    table.insert(queue, { argv = fill(store.unset, opt.key), key = opt.key, file = pg.file })
    st.override[pg.id .. ":" .. opt.key] = { unset = true }
  else
    table.insert(queue, { argv = fill(store.set, opt.key, payload, tostring(v)), key = opt.key, file = pg.file })
    st.override[pg.id .. ":" .. opt.key] = { v = v, from = if store["local"] then "this machine" else "deck" }
  end
  render()
  runNext()
end

-- ------------------------------------------------------------------------------------------------ try (preview)
-- A try hides the panel while the preview runs and brings it back on the same page and section with the tried
-- option in view: when the preview process ends (a window closed, or a failure to start), or - for a desktop
-- preview that applies and returns at once (`bro wallpaper try`) - after a short peek. A watchdog brings it back
-- after 5 minutes whatever happens: never neither.
local function reopen(gen)
  if st.preview == nil or st.preview.gen ~= gen then return end
  -- a preview that failed at once can end before Noctalia has finished closing the panel: come back a moment later
  if nowMs() - (st.closedAt or 0) < 400 then
    noctalia.runAsync({ "sleep", "0.4" }, H.guarded("reopen", function() reopen(gen) end))
    return
  end
  local p = st.preview
  st.preview = nil
  if sys.TEST then noctalia.log("topshelf customize preview over: reopening=" .. tostring(not open)) end
  if open then
    st.note = p.note
    ensureSection(true)
    render()
  else
    st.restore = p
    noctalia.togglePanel(ID)
  end
end

-- one shared watchdog (not one sleeper per try): a preview still running after 5 minutes gets the panel back
local function armWatchdog()
  if st.wd then return end
  st.wd = true
  noctalia.runAsync({ "sleep", "60" }, H.guarded("try-watchdog", function()
    st.wd = false
    local p = st.preview
    if p == nil then return end
    if nowMs() - p.started >= 290000 then reopen(p.gen) else armWatchdog() end
  end))
end

local function try(opt, c, idx)
  local pg, m = curPage(), shownModel()
  if pg == nil or m == nil or type(m.try) ~= "table" or opt.try == false or c.try == false
    or st.preview or st.busy > 0 or st.dialog then return end
  local argv = bro(fill(m.try, opt.key, encode(c.value), tostring(c.value)))
  local gen = (st.previewGen or 0) + 1
  st.previewGen = gen
  st.preview = { gen = gen, page = pg.id, section = st.section, idx = idx or st.cursor, kbd = st.kbd, started = nowMs(), decisions = type(m.after_try) == "table" }
  if sys.TEST then noctalia.log("topshelf customize try: " .. encode(argv)) end
  local peek = math.clamp(tonumber(m.try_peek_ms) or 3500, 500, 20000)
  local function start()
    local ok = noctalia.runStream(openEnded.command(argv), openEnded.reader(H.guarded("try", function(r)
      if st.preview == nil or st.preview.gen ~= gen then return end
      local took = nowMs() - st.preview.started
      if r.exitCode ~= 0 then
        st.preview.note = errLine(r, "the preview didn't start (exit " .. tostring(r.exitCode) .. ")")
        reopen(gen)
      else
        if st.preview.decisions then st.activeTry[pg.id] = true end
        if took < 1500 then
          -- applied to the desktop and returned: let it be seen, then come back
          local waiting = noctalia.runAsync({ "sleep", string.format("%.1f", peek / 1000) }, H.guarded("peek", function() reopen(gen) end))
          if not waiting then reopen(gen) end
        else
          reopen(gen)
        end
      end
    end)))
    if not ok then st.preview.note = "couldn't start the preview"; reopen(gen); return end
    armWatchdog()
  end
  -- out of the way first (Peace Out's 150 ms exit), then the preview
  H.closeThen(function()
    panel.close()
    open = false              -- closed by us now (onClose arrives later): a quick failure must still bring it back
    st.closedAt = nowMs()
    start()
  end)
end
-- Noctalia's drop zones only handle drags originating in the shell. Use a Wayland GTK window
-- for external drops, and the same helper for the folder chooser.
local function pickFiles(mode, idx, receive, initial)
  local pg = curPage()
  if not pg or st.dialog or st.preview or st.busy > 0 then return end
  local view = { page = pg.id, section = st.section, idx = idx, kbd = st.kbd }
  st.dialog, st.note = true, nil
  local picker = { "python3", "-I", PICKER, mode, initial or "" }
  local ok = noctalia.runStream(openEnded.command(picker, true), openEnded.reader(H.guarded("file picker", function(r)
    st.dialog = nil
    if r.exitCode ~= 0 then
      st.note = errLine(r, "couldn't open the file picker")
    else
      local paths = decode(r.stdout)
      if paths and #paths > 0 then receive(paths) end
    end
    local function returnToPage()
      if open then
        render()
      else
        view.note = st.note
        view.dirtyText = st.dirtyText
        st.restore = view
        noctalia.togglePanel(ID)
      end
    end
    if open or nowMs() - view.closedAt >= 400
      or not noctalia.runAsync({ "sleep", "0.4" }, H.guarded("return from picker", returnToPage)) then
      returnToPage()
    end
  end)))
  if ok then
    view.closedAt = nowMs()
    panel.close()
    open = false
  else
    st.dialog = nil
    st.note = "couldn't open the file picker"
    render()
  end
end

local function swatch(kind)
  local cols
  if kind == "heat" then cols = { H.pal.good, H.pal.warn, H.pal.bad }
  elseif kind == "accent" then cols = { H.pal.accent, H.pal.accent2 }
  elseif kind == "split" then cols = { H.pal.rainbow[7], H.pal.rainbow[5], H.pal.rainbow[3], H.pal.rainbow[1] }
  elseif type(kind) == "string" and string.match(kind, "^#%x%x%x%x%x%x$") then cols = { kind }
  else cols = H.pal.rainbow end
  local segs = {}
  for i, c in ipairs(cols) do segs[i] = ui.box({ width = 22 / #cols, height = 6, fill = c, softness = 1 }) end
  return ui.row({ gap = 0 }, segs)
end

local function preview(p)
  if type(p) ~= "table" then return nil end
  if p.swatch then return swatch(p.swatch) end
  if p.detail or p.image then return ui.image({ path = p.detail or p.image, width = 18, height = 18, fit = "cover", radius = 2 }) end
  if p.glyph then return ui.glyph({ name = p.glyph, size = 14, color = H.pal.accent }) end
  return nil
end

local function chip(key, label, on, onClick, pv, help, pick, optIn, maxW)
  local click = H.target(key, onClick)
  local kids = {}
  local pvn = preview(pv)
  if pvn then table.insert(kids, pvn) end
  if pick and not optIn then table.insert(kids, H.star(12)) end
  table.insert(kids, H.label(tostring(label), 10, if on then "on_surface" else "on_surface_variant", if on then "bold" else "medium", maxW))
  -- `opt_in` (glitches on purpose): a warn-colored tag, and a warn edge instead of the rainbow when picked
  if optIn then table.insert(kids, H.label("opt-in", 8, H.pal.warn, "heavy")) end
  -- the choice's explanation is its hover text (keeps every section on one laptop screen)
  return H.frame({ h = 28, cut = 6, tooltip = help, cuts = { tl = true, br = true }, ew = 1, row = true, padH = 3, gap = 6,
    fill = if on then "surface_container/0.45" else "surface_container/0.18",
    edge = if optIn and on then core.alpha(H.pal.warn, 0.6) elseif on then core.alpha(H.pal.accent, 0.4) else "outline_variant/0.4",
    lead = if optIn and on then H.pal.warn elseif on then H.pal.accent else "outline_variant/0.6",
    rainbow = on and not optIn and H.RAINBOW, glow = if on then 2.5 else 1, onClick = click }, kids)
end

local function loopHover(key, source)
  return H.guarded("preview loop", function(state)
    if state ~= "true" then
      if st.tileLoop and st.tileLoop.key == key then st.tileLoop = nil; render() end
      return
    end
    local m = shownModel()
    if not open or not m or m.less_motion or st.lean or st.live or st.tileLoop and st.tileLoop.key == key then return end
    local loop = { key = key, option = string.match(key, "^[^:]+") }
    st.tileLoop = loop
    local started = noctalia.runAsync({ "python3", "-I", HELPER, "loop", "--path", source,
      "--assets", noctalia.pluginDir() }, H.guarded("loop frames", function(r)
        if st.tileLoop ~= loop or not open then return end
        local data = decode(r.stdout)
        local frames = list(data and data.frames)
        if #frames < 2 then st.tileLoop = nil; return end
        loop.frames, loop.frame, loop.next = frames, 1, nowMs()
        panel.setNeedsFrameTick(true)
      end))
    if not started then st.tileLoop = nil end
  end)
end

-- three per row (was 148 x 84 before the body scrolled and the thumb took its gutter)
local TILE_W = math.floor((OW - 2 * 6) / 3)
local TILE_H = math.floor(TILE_W * 9 / 16 + 0.5)
-- `"tiles": { "size": "large" }`: two per row, 16:9 (LongBoard's wallpapers)
local LARGE_W = math.floor((OW - 6) / 2)
local LARGE_H = math.floor(LARGE_W * 9 / 16)
-- an image choice as a tile: the picture in a chamfered frame, the label under it, a play button when the page can
-- try choices, the rainbow star on BrOS's pick; the selected one ringed in the rainbow
local function tile(key, c, on, onClick, onTry, large, pick, onOnly, strip)
  local TILE_W, TILE_H = if strip then OW elseif large then LARGE_W else TILE_W, if strip then 32 elseif large then LARGE_H else TILE_H
  local click = H.target(key, onClick)
  local pv = if type(c.preview) == "table" then c.preview else {}
  local loop = st.tileLoop
  local img = if loop and loop.key == key and loop.image then loop.image else
    (if strip then pv.detail or pv.strip or pv.image else pv.image)
  local source = pv.loop or pv.anim or pv.animation
  local hover = if type(source) == "string" then loopHover(key, source) else nil
  if H.TEST and hover then H.hovers[key] = hover end
  local optIn = c.opt_in == true
  pick = pick and not optIn
  local labelRow = {}
  if on then table.insert(labelRow, ui.glyph({ name = "check", size = 12, color = if optIn then H.pal.warn else H.pal.accent })) end
  if pick then table.insert(labelRow, H.star(12)) end
  table.insert(labelRow, H.label(tostring(c.label), 9.5, if on then "on_surface" else "on_surface_variant", if on then "bold" else "medium",
    TILE_W - (if onTry or onOnly then 40 else 14) - (if on then 16 else 0) - (if pick then 16 else 0) - (if optIn then 36 else 0)))
  if optIn then table.insert(labelRow, H.label("opt-in", 8, H.pal.warn, "heavy")) end
  if onTry or onOnly then table.insert(labelRow, ui.spacer({ flexGrow = 1 })) end
  if onTry then
    table.insert(labelRow, H.iconButton("player-play", onTry, false, "try " .. c.label))
  elseif onOnly then
    table.insert(labelRow, H.iconButton("target", onOnly, false, "only " .. tostring(c.label)))
  end
  return ui.column({ gap = 3, width = TILE_W, tooltip = c.help }, {
    H.frame({ key = key .. (if on then ":selected" else ":unselected"), w = TILE_W, h = TILE_H, cut = 8, cuts = { tl = true, br = true }, ew = if on then 1.5 else 1, row = true, justify = "center",
      gap = 0, fill = "surface_container/0.25",
      edge = if optIn and on then core.alpha(H.pal.warn, 0.6) elseif on then core.alpha(H.pal.accent, 0.5) else "outline_variant/0.4",
      lead = if optIn and on then H.pal.warn elseif on then H.pal.accent else "outline_variant/0.7",
      rainbow = on and not optIn and H.RAINBOW, glow = if on then 3 else 1, onClick = click, onHover = hover }, {
      if img then ui.image({ path = img, width = TILE_W - 10, height = TILE_H - 10, fit = if strip then "contain" else "cover", radius = 2 })
        else ui.glyph({ name = (type(c.preview) == "table" and c.preview.glyph) or "photo", size = 22, color = H.pal.accent }),
    }),
    ui.row({ gap = 4, align = "center", height = 30 }, labelRow),
  })
end

local function wrapRows(items, perRow)
  local rows, cur = {}, {}
  for _, it in ipairs(items) do
    table.insert(cur, it)
    if #cur == perRow then table.insert(rows, ui.row({ gap = 6 }, cur)); cur = {} end
  end
  if #cur > 0 then table.insert(rows, ui.row({ gap = 6 }, cur)) end
  return ui.column({ gap = 6 }, rows)
end

local function isTiles(opt)
  if opt.layout == "tiles" then return true end
  local cs = choicesOf(opt)
  if opt.layout == "chips" or #cs == 0 then return false end
  for _, c in ipairs(cs) do
    if not (type(c.preview) == "table" and c.preview.image) then return false end
  end
  return true
end


local function trim(text)
  return string.match(text, "^%s*(.-)%s*$") or ""
end

local function textFormat(opt)
  if type(opt.format) == "string" then return opt.format end
  local ph = tostring(opt.placeholder or "")
  if string.match(ph, "^#%x%x%x%x%x%x%s*,") then return "color-list" end
  if string.match(ph, "^#%x%x%x%x%x%x%x%x$") then return "color-alpha" end
  if string.match(ph, "^#%x%x%x%x%x%x$") then return "color" end
  if opt.json_input or type(opt.default) == "table" then return "json-object" end
  return nil
end

local function parseText(opt, s, format)
  if opt.max_bytes and #s > opt.max_bytes then return nil, string.format("Use at most %d bytes", opt.max_bytes) end
  if s == "" then
    if opt.min_items then return nil, string.format("Use at least %d colors", opt.min_items) end
    return if opt.empty_is_value == true then s else nil
  end
  if format == "json-object" then
    local object = string.match(s, "^%s*{") and decode(s)
    if not object then return nil, "Enter a JSON object" end
    return object
  end
  if format == "color-list" then
    local colors = {}
    for part in string.gmatch(s .. ",", "(.-),") do
      local color = trim(part)
      if not string.match(color, "^#%x%x%x%x%x%x$") then return nil, "Separate #RRGGBB colors with commas" end
      colors[#colors + 1] = color
    end
    if opt.min_items and #colors < opt.min_items then return nil, string.format("Use at least %d colors", opt.min_items) end
    if opt.max_items and #colors > opt.max_items then return nil, string.format("Use at most %d colors", opt.max_items) end
    return colors
  end
  if format == "color" or format == "color-alpha" then
    local pattern = if format == "color-alpha" then "^#%x%x%x%x%x%x%x%x$" else "^#%x%x%x%x%x%x$"
    if not string.match(s, pattern) then
      return nil, if format == "color-alpha" then "Enter a #RRGGBBAA color" else "Enter a #RRGGBB color"
    end
  end
  return s
end

-- A connector is selected locally. Only choosing a scene or clearing an override writes the map.
local function outputControl(opt, pg)
  local function current()
    local facts = st.facts[pg.file]
    local entry = facts and facts.values and facts.values[opt.key]
    return if entry and type(entry.value) == "table" then entry.value else nil
  end
  local map = current()
  if not map then
    local facts = st.facts[pg.file]
    if facts and (facts.error or facts.values) then
      return ui.row({ gap = 6 }, {
        H.label(facts.error or "Output settings unavailable", 10, H.pal.warn, "medium", OW - 90),
        H.action("refresh", "Retry", function() st.facts[pg.file] = nil; requestFacts(shownModel()); render() end),
      })
    end
    return H.label("Reading output overrides…", 10, "on_surface_variant", "medium", OW)
  end

  local view = st.outputView
  local names, present = {}, {}
  local function include(name)
    if type(name) == "string" and name ~= "" and not present[name] then
      names[#names + 1] = name
      present[name] = true
    end
  end
  for name in pairs(map) do include(name) end
  table.sort(names)
  for _, output in ipairs(list(noctalia.outputs())) do include(output.name) end
  include(view.connector)
  local selected = view.connector or names[1]
  local fields = list(opt.fields)
  local field = fields[view.field or 1]
  local rule = list(map[selected])
  local function choose(name)
    if type(name) ~= "string" or not string.find(name, "%S") then return end
    view.connector, view.page, view.adding = name, nil, false
    render()
  end
  local function save(v, remove)
    local latest = current()
    if not latest or not selected or not field or st.outputView ~= view or not curPage() or curPage().file ~= pg.file
      or st.busy > 0 or #queue > 0 or st.override[pg.id .. ":" .. opt.key] then return end
    local changed = table.clone(latest)
    local patch = table.clone(list(latest[selected]))
    patch[field.name] = v
    changed[selected] = if not remove and next(patch) then patch else nil
    if remove then view.connector, view.page = nil, nil end
    set(opt, changed)
  end
  local function card(f, v)
    return list(f._catalog)[v] or { value = v, label = v }
  end

  local rows, connectors = {}, {}
  for _, name in ipairs(names) do
    local scene = list(map[name]).background
    local owner = fields[1] and card(fields[1], scene)
    connectors[#connectors + 1] = chip("output:" .. name, name, name == selected,
      function() choose(name) end, owner and owner.preview, name, nil, nil, TILE_W - 55)
  end
  rows[#rows + 1] = ui.row({ gap = 6, align = "center" }, {
    wrapRows(connectors, 3), ui.spacer({ flexGrow = 1 }),
    H.iconButton("plus", function() view.adding = not view.adding; render() end, view.adding, "Add connector"),
  })
  if view.adding or not selected then
    local key = pg.id .. ":" .. opt.key
    rows[#rows + 1] = ui.row({ gap = 6 }, {
      ui.input({ key = "output-name", placeholder = "Exact connector name", controlSize = "sm", flexGrow = 1,
        onChange = function(raw) st.mapNew[key] = raw end, onSubmit = choose }),
      H.action("check", "Select", function() choose(st.mapNew[key]) end),
    })
  end
  if selected and field then
    local tabs = {}
    for i, f in ipairs(fields) do
      local saved = rule[f.name]
      local label = f.label .. " · " .. (if saved ~= nil then card(f, saved).label else "Inherit")
      tabs[#tabs + 1] = chip("output-field:" .. f.name, label, field == f, function()
        view.field, view.page = i, nil; render()
      end)
    end
    rows[#rows + 1] = ui.row({ gap = 6, align = "center" }, tabs)
    local choices = list(field.choices)
    local pages = math.max(1, math.ceil(#choices / 3))
    local page = math.clamp(view.page or math.floor(((table.find(choices, rule[field.name]) or 1) - 1) / 3), 0, pages - 1)
    local gallery = {}
    for i = page * 3 + 1, math.min(page * 3 + 3, #choices) do
      local v = choices[i]
      local c = card(field, v)
      local pick = function() if rule[field.name] ~= v then save(v, false) end end
      local key = "output-choice:" .. v
      gallery[#gallery + 1] = if type(c.preview) == "table" and c.preview.image
        then tile(key, c, rule[field.name] == v, pick) else chip(key, c.label, rule[field.name] == v, pick)
    end
    rows[#rows + 1] = ui.row({ gap = 6 }, gallery)
    local actions = {}
    if rule[field.name] ~= nil then
      actions[#actions + 1] = H.action("restore", "Inherit " .. field.label, function() save(nil, false) end)
    end
    if map[selected] then
      actions[#actions + 1] = H.iconButton("x", function() save(nil, true) end, false, "Clear " .. selected)
    end
    actions[#actions + 1] = ui.spacer({ flexGrow = 1 })
    actions[#actions + 1] = H.label(tostring(page + 1) .. " / " .. tostring(pages), 10, "on_surface_variant", "medium")
    actions[#actions + 1] = H.iconButton("chevron-left", function() view.page = (page - 1) % pages; render() end, false, "Previous choices")
    actions[#actions + 1] = H.iconButton("chevron-right", function() view.page = (page + 1) % pages; render() end, false, "Next choices")
    rows[#rows + 1] = ui.row({ gap = 6, align = "center" }, actions)
  end
  return ui.column({ gap = 5 }, rows)
end

local function playEvent(key, choice)
  if st.playingEvent then return end
  st.note, st.playingEvent = nil, true
  local args = if choice == nil then { "bro", "boombox", "try", key } else { "bro", "boombox", "preview", key, choice }
  local ok = noctalia.runAsync(bro(args), H.guarded("audition sound", function(r)
    st.playingEvent = false
    if r.exitCode ~= 0 then st.note = errLine(r, "couldn't play this sound") end
    if open then render() end
  end), 15000)
  if not ok then
    st.playingEvent, st.note = false, "couldn't play this sound"
  end
  render()
end

local function control(opt)
  local v = value(opt)
  local pg, m = curPage(), shownModel()
  local cs = choicesOf(opt)
  local idx = opt._idx
  -- `"try": false` on an option: no play buttons on its choices even when the page can try
  local canTry = st.live ~= nil or (type(m.try) == "table" and opt.try ~= false)
  local bruddySound = pg.id == "boombox" and string.sub(opt.key, 1, 7) == "bruddy-"
  local function previewChoice(c)
    if bruddySound then playEvent(opt.key, c.value)
    elseif st.live then liveDraft(opt.key, c.value, true)
    else try(opt, c, idx) end
  end
  if opt.type == "toggle" then
    local on = v == true
    local pick = pickValue(opt)
    local items = { chip(opt.key .. ":toggle", if on then "On" else "Off", on, function() set(opt, not on) end, nil, nil, pick == on) }
    if type(pick) == "boolean" and pick ~= on then
      table.insert(items, H.star(12))
      table.insert(items, H.label(if pick then "BrOS pick: On" else "BrOS pick: Off", 9, "on_surface_variant", "medium"))
    end
    if bruddySound then
      table.insert(items, H.iconButton("player-play", function() playEvent(opt.key, "on") end, false, "Play " .. tostring(opt.label)))
    elseif pg.id == "boombox" and opt.key ~= "enabled" then
      table.insert(items, H.iconButton("player-play", function() playEvent(opt.key) end, false, "Play " .. tostring(opt.label)))
    end
    return ui.row({ gap = 6, align = "center" }, items)
  elseif opt.type == "choice" then
    local dk = m.key .. ":" .. tostring(opt.key)
    if opt.choices_from and st.dyn[dk] == "error" then
      return ui.row({ gap = 8, align = "center" }, {
        H.label((st.choices[dk] or {}).error or "couldn't load the choices", 9.5, H.pal.warn, "medium", OW - 110),
        H.action("refresh", "retry", function() st.dyn[dk] = nil; requestChoices(m, opt, true); render() end),
      })
    end
    if opt.choices_from and st.dyn[dk] ~= "done" then
      return H.label("loading...", 9.5, "on_surface_variant", "medium")
    end
    if #cs == 0 then return H.label("nothing to pick here yet", 9.5, "on_surface_variant", "medium") end
    if isTiles(opt) then
      -- tiles with paging: six at a time (two rows of three), or `"tiles": { "size": "large", "per_view": N }` -
      -- two per row, twelve at a time by default (the panel scrolls)
      local large = type(opt.tiles) == "table" and opt.tiles.size == "large"
      local strip = type(opt.tiles) == "table" and opt.tiles.size == "strip"
      local pageKey = pg.id .. ":" .. opt.key
      local per = math.clamp(math.floor(tonumber(type(opt.tiles) == "table" and opt.tiles.per_view or nil) or (if large then 12 else 6)), 2, 48)
      local n = #cs
      local p0 = math.clamp(st.tilePage[pageKey] or 0, 0, math.max(0, math.ceil(n / per) - 1))
      local items = {}
      for i = p0 * per + 1, math.min(n, p0 * per + per) do
        local c = cs[i]
        items[#items + 1] = tile(opt.key .. ":" .. tostring(c.value), c, v == c.value, function() set(opt, c.value, true) end,
          if canTry and c.try ~= false then function() previewChoice(c) end else nil, large, c.pick or isPick(opt, c.value), nil, strip)
      end
      local parts = { wrapRows(items, if strip then 1 elseif large then 2 else 3) }
      if n > per then
        table.insert(parts, ui.row({ gap = 6, align = "center", justify = "end" }, {
          H.label(string.format("%d-%d of %d", p0 * per + 1, math.min(n, p0 * per + per), n), 9, "on_surface_variant", "medium"),
          H.iconButton("chevron-left", function() st.tilePage[pageKey] = math.max(0, p0 - 1); render() end, false, opt.key .. " previous"),
          H.iconButton("chevron-right", function() st.tilePage[pageKey] = p0 + 1; render() end, false, opt.key .. " next"),
        }))
      end
      return ui.column({ gap = 6 }, parts)
    end
    if #cs == 0 then return H.label("nothing to pick here yet", 9.5, "on_surface_variant", "medium") end
    local items = {}
    for _, c in ipairs(cs) do
      local row = chip(opt.key .. ":" .. tostring(c.value), c.label, v == c.value, function() set(opt, c.value, true) end, c.preview, c.help, c.pick or isPick(opt, c.value), c.opt_in == true)
      if canTry and c.try ~= false then
        row = ui.row({ gap = 2, align = "center" }, { row, H.iconButton("player-play", function() previewChoice(c) end, false, "try " .. tostring(c.label)) })
      end
      items[#items + 1] = row
    end
    return wrapRows(items, if canTry then 2 elseif #items > 3 then 4 else 3)
  elseif opt.type == "multi" then
    local sel = if type(v) == "table" then v else {}
    local on = {}
    if v == nil then for _, c in ipairs(cs) do on[c.value] = true end else for _, x in ipairs(sel) do on[x] = true end end
    local items = {}
    for _, c in ipairs(cs) do
      items[#items + 1] = chip(opt.key .. ":" .. tostring(c.value), c.label, on[c.value] == true, function()
        local out = table.clone(sel)
        if v == nil then for _, initial in ipairs(cs) do table.insert(out, initial.value) end end
        local index = table.find(out, c.value)
        if index then table.remove(out, index) else table.insert(out, c.value) end
        set(opt, out)
      end, c.preview, c.help, c.pick or isPick(opt, c.value))
    end
    return wrapRows(items, 5)
  elseif opt.type == "pool" then
    -- a pool (Drip's effects): every choice a toggle chip; the selection is what gets used ("shuffle among the
    -- selected" when there are several, "always X" when one). `opt_in` choices (glitch) are never in the default,
    -- carry a warn-colored "opt-in" tag and a warn edge when picked. `min` (default 1) keeps at least that many.
    -- The target button next to each chip picks it alone.
    local sel = if type(v) == "table" then v else {}
    local on, n = {}, 0
    for _, x in ipairs(sel) do on[x] = true end
    local labelOf = {}
    for _, c in ipairs(cs) do labelOf[c.value] = tostring(c.label); if on[c.value] then n += 1 end end
    local minSel = math.max(0, math.floor(tonumber(opt.min) or 1))
    local function toggle(c)
      if on[c.value] == true and n <= minSel then st.note = string.format("%s: keep at least %d", tostring(opt.label), minSel); render(); return end
      local out = {}
      for _, c2 in ipairs(cs) do
        local want = on[c2.value] == true
        if c2.value == c.value then want = not want end
        if want then table.insert(out, c2.value) end
      end
      set(opt, out)
    end
    local items = {}
    local tiles = isTiles(opt)
    for _, c in ipairs(cs) do
      local picked = on[c.value] == true
      if tiles then
        -- every choice has a picture (Drip's effects): tiles, picked ones ringed, a target button picks one alone
        items[#items + 1] = tile(opt.key .. ":" .. tostring(c.value), c, picked, function() toggle(c) end, nil, false,
          c.pick or isPick(opt, c.value), function() set(opt, { c.value }) end)
        continue
      end
      local kids = {}
      local pvn = preview(c.preview)
      if pvn then table.insert(kids, pvn) end
      if not c.opt_in and (c.pick or isPick(opt, c.value)) then table.insert(kids, H.star(12)) end
      table.insert(kids, H.label(tostring(c.label), 10, if picked then "on_surface" else "on_surface_variant", if picked then "bold" else "medium"))
      if c.opt_in then table.insert(kids, H.label("opt-in", 8, H.pal.warn, "heavy")) end
      local click = H.target(opt.key .. ":" .. tostring(c.value), function()
        if picked and n <= minSel then st.note = string.format("%s: keep at least %d", tostring(opt.label), minSel); render(); return end
        local out = {}
        for _, c2 in ipairs(cs) do
          local want = on[c2.value] == true
          if c2.value == c.value then want = not want end
          if want then table.insert(out, c2.value) end
        end
        set(opt, out)
      end)
      local warnEdge = c.opt_in and picked
      local chipNode = H.frame({ h = 28, cut = 6, tooltip = c.help, cuts = { tl = true, br = true }, ew = 1, row = true, padH = 3, gap = 6,
        fill = if picked then "surface_container/0.45" else "surface_container/0.18",
        edge = if warnEdge then core.alpha(H.pal.warn, 0.6) elseif picked then core.alpha(H.pal.accent, 0.4) else "outline_variant/0.4",
        lead = if warnEdge then H.pal.warn elseif picked then H.pal.accent else "outline_variant/0.6",
        rainbow = picked and not c.opt_in and H.RAINBOW, glow = if picked then 2.5 else 1, onClick = click }, kids)
      items[#items + 1] = ui.row({ gap = 2, align = "center" }, { chipNode,
        H.iconButton("target", function() set(opt, { c.value }) end, false, "only " .. tostring(c.label)) })
    end
    local summary
    if n == 0 then summary = opt.empty_label or "none: Hyprland's own animation"
    elseif n == 1 then
      local only = nil
      for _, c in ipairs(cs) do if on[c.value] then only = c.value end end
      summary = "always " .. (labelOf[only] or tostring(only))
    else summary = string.format(opt.shuffle_label or "shuffles among the %d picked", n) end
    return ui.column({ gap = 6 }, { wrapRows(items, 3), H.label(summary, 9, "on_surface_variant", "bold", OW) })
  elseif opt.type == "order" then
    local list = if type(v) == "table" then table.clone(v) else {}
    local labelOf, inList = {}, {}
    for _, c in ipairs(cs) do labelOf[c.value] = c.label end
    local inBar = {}
    for i, x in ipairs(list) do
      inList[x] = true
      local row = {}
      if i > 1 then
        table.insert(row, H.iconButton("chevron-left", function()
          list[i], list[i - 1] = list[i - 1], list[i]; set(opt, list)
        end, false, "move " .. (labelOf[x] or x) .. " left"))
      end
      table.insert(row, chip(opt.key .. ":" .. x, labelOf[x] or x, true, function() table.remove(list, i); set(opt, list) end))
      inBar[#inBar + 1] = ui.row({ gap = 2, align = "center" }, row)
    end
    local avail = {}
    for _, c in ipairs(cs) do
      if not inList[c.value] then
        avail[#avail + 1] = chip(opt.key .. ":" .. c.value, "+ " .. c.label, false, function() table.insert(list, c.value); set(opt, list) end)
      end
    end
    local parts = { wrapRows(inBar, 5) }
    if #avail > 0 then table.insert(parts, wrapRows(avail, 6)) end
    return ui.column({ gap = 6 }, parts)
  elseif opt.type == "slider" then
    -- a slider (Boombox's volume): the drag stays local, one `set` on release (`min`, `max`, `step`, `unit`)
    local lo, hi = tonumber(opt.min) or 0, tonumber(opt.max) or 100
    local step = tonumber(opt.step) or 1
    local dk = pg.id .. ":" .. tostring(opt.key)
    st.drag = st.drag or {}
    local drag = st.drag
    local cur = drag[dk] or math.clamp(tonumber(v) or tonumber(opt.default) or lo, lo, hi)
    local function round(x) return math.clamp(math.floor(x / step + 0.5) * step, lo, hi) end
    return ui.row({ gap = 10, align = "center" }, {
      ui.slider({ key = "slider-" .. dk, min = lo, max = hi, step = step, value = cur, controlSize = "sm", flexGrow = 1,
        onChange = H.guarded("slider change", function(x)
          if st.drag ~= drag then return end
          local val = round(tonumber(x) or cur)
          -- The widget can echo a new saved value while its props update.
          if val == (drag[dk] or cur) then return end
          st.activeOption = opt._idx
          drag[dk] = val
          st.dragDraft = { key = opt.key, value = val }
          panel.setNeedsFrameTick(true)
        end),
        onDragEnd = H.guarded("slider release", function(x)
          if st.drag ~= drag then return end
          local val = round(tonumber(x) or drag[dk] or cur)
          drag[dk], st.dragDraft = nil, nil
          set(opt, val)
        end) }),
      H.label(string.format(if step < 1 then "%.2f" else "%d", cur) .. tostring(opt.unit or ""), 11, "on_surface", "heavy", 70),
    })
  elseif opt.type == "readonly" then
    local text = if v == nil or v == "" then "—" elseif type(v) == "table" then encode(v)
      elseif type(v) == "boolean" then (if v then "Yes" else "No") else tostring(v)
    return H.label(text, 10.5, "on_surface", "medium", OW)
  elseif opt.type == "action" then
    local argv = list(opt.argv)
    return ui.row({ gap = 0 }, { H.action(opt.icon or "player-play", tostring(opt.button or opt.label or "Run"), function()
      if #argv == 0 or st.confirm or st.busy > 0 then return end
      requireConfirmation(opt, argv, function()
        st.note = nil
        table.insert(queue, { argv = fill(argv, opt.key, "", ""), key = opt.label or opt.key, action = true, file = pg.file,
          done = if opt.close_panel == true then function() panel.close() end else nil })
        runNext()
        render()
      end)
    end) })
  elseif opt.type == "number" then
    local n = tonumber(v) or opt.default or 0
    local step = opt.step or 1
    local function round(x) return math.floor(x / step + 0.5) * step end
    return ui.row({ gap = 8, align = "center" }, {
      H.iconButton("minus", function() set(opt, round(math.max(opt.min or -1e9, n - step))) end, false, opt.key .. " down"),
      H.label(string.format(if step < 1 then "%.2f" else "%d", n) .. (opt.unit or ""), 12, "on_surface", "heavy"),
      H.iconButton("plus", function() set(opt, round(math.min(opt.max or 1e9, n + step))) end, false, opt.key .. " up"),
    })
  elseif opt.type == "text" then
    local key = pg.id .. ":" .. opt.key
    local format = textFormat(opt)
    local current = if type(v) == "string" then v elseif type(v) == "table" and format == "color-list" then table.concat(v, ", ")
      elseif type(v) == "table" and format == "json-object" then encode(v) else ""
    if not st.dirtyText[key] and st.text[key] ~= current then
      st.text[key] = current
      st.textRevision[key] = (st.textRevision[key] or 0) + 1
    end
    local function errorMessage(msg)
      st.textError[key] = msg
      render()
    end
    local function apply()
      local s = st.text[key] or ""
      if opt.picker == "directory" and opt.set and s == "" and opt.empty_is_value ~= true then return end
      local parsed, err = parseText(opt, s, format)
      if err then errorMessage(err); return end
      local function keep()
        st.textError[key] = nil
        if opt.empty_is_value == true or opt.min_items then st.dirtyText[key] = nil end
        set(opt, parsed)
      end
      if s ~= "" and type(opt.pattern) == "string" then
        local started = noctalia.runAsync({ "python3", "-I", HELPER, "validate", "--file", m.file,
          "--section", tostring(m.n), "--key", opt.key, "--value", s }, H.guarded("text validation", function(r)
            if not open or shownModel() ~= m or st.text[key] ~= s then return end
            local data = decode(r.stdout)
            if data and data.ok then keep() else errorMessage((data and data.error) or "Couldn't validate this value") end
          end))
        if not started then errorMessage("Couldn't start validation") end
      else keep() end
    end
    local function update(s)
      st.text[key], st.dirtyText[key] = s, true
      liveDraft(opt.key, s, false)
      if format == "color-list" and type(opt.preview) == "table" and type(opt.preview.argv) == "table" then render() end
    end
    local controls = {
      ui.input({ key = "text-" .. key .. "-" .. tostring(st.textRevision[key] or 0), value = st.text[key] or "",
        placeholder = opt.placeholder or "", controlSize = "sm", flexGrow = 1,
        onChange = H.guarded("text change", update), onSubmit = H.guarded("text submit", function(s) update(s); apply() end) }),
    }
    local mode = if opt.picker == "directory" then "folder" elseif opt.picker == "image" then "image"
      elseif format == "color-alpha" then format elseif format == "color" or format == "color-list" then "color" else nil
    local indexedColors = format == "color-list" and opt.min_items and opt.max_items
    if mode and not indexedColors then
      local isColor = mode == "color" or mode == "color-alpha"
      table.insert(controls, H.action(if isColor then "palette" else "folder-open", if isColor then "Pick color" else "Browse…", function()
        pickFiles(mode, idx, function(paths)
          local text = st.text[key] or ""
          update(if format == "color-list" and text ~= "" then text .. ", " .. paths[1] else paths[1])
          st.textRevision[key] = (st.textRevision[key] or 0) + 1
        end)
      end))
    end
    table.insert(controls, H.action("check", "apply", apply))
    local input = ui.row({ gap = 6, align = "center" }, controls)
    if st.textError[key] then input = ui.column({ gap = 4 }, { input, H.label(st.textError[key], 9.5, H.pal.warn, "medium", OW) }) end
    if indexedColors then
      local colors = parseText(opt, st.text[key] or "", format) or list(v)
      local swatches = {}
      local function pickStop(i)
        pickFiles("color", idx, function(paths)
          local edited = table.clone(colors)
          edited[i] = paths[1]
          update(table.concat(edited, ", "))
          st.textRevision[key] = (st.textRevision[key] or 0) + 1
        end, colors[i])
      end
      for i, color in ipairs(colors) do
        swatches[i] = chip(key .. ":color:" .. i, color, false, function() pickStop(i) end, { swatch = color },
          if i == 1 then "Pick core color" elseif i == #colors then "Pick edge color" else "Pick middle color")
      end
      if #colors < opt.max_items then
        swatches[#swatches + 1] = H.action("plus", "Add color", function() pickStop(#colors + 1) end)
      end
      input = ui.column({ gap = 5 }, { input, wrapRows(swatches, 4) })
    end
    if #cs == 0 then return input end
    local presets = {}
    for _, c in ipairs(cs) do
      presets[#presets + 1] = tile(opt.key .. ":" .. c.value, c, v == c.value, function()
        st.text[key] = c.value
        st.textRevision[key] = (st.textRevision[key] or 0) + 1
        set(opt, c.value)
      end, nil, false, c.pick or isPick(opt, c.value))
    end
    return ui.column({ gap = 6 }, { wrapRows(presets, 3), input })
  elseif opt.type == "map" and type(opt.entries) == "table" then
    local current = if type(v) == "table" then v else {}
    local items = {}
    for _, entry in ipairs(opt.entries) do
      local selected = current[entry.value]
      items[#items + 1] = chip(opt.key .. ":" .. entry.value,
        entry.label .. " · " .. (selected or "default"), selected ~= nil, function()
          local changed = table.clone(current)
          local index = table.find(opt.values, selected) or 0
          changed[entry.value] = opt.values[index + 1]
          set(opt, changed)
        end, nil, "Cycle through the meter's colors")
    end
    return wrapRows(items, 3)
  elseif opt.type == "map" then
    if opt.map_target == "output" then return outputControl(opt, pg) end
    local m = if type(v) == "table" then v else {}
    local rows, names = {}, {}
    for matcher in pairs(m) do table.insert(names, matcher) end
    table.sort(names)
    local fields = list(opt.fields)
    local nk = pg.id .. ":" .. opt.key
    local function currentRules()
      -- The memoized row can outlive a model refresh when the saved value
      -- matches the optimistic value. Read from the current model before editing.
      local model = shownModel()
      if model then
        for _, currentOpt in ipairs(model.section.options) do
          if currentOpt.key == opt.key then
            local latest = value(currentOpt)
            return if type(latest) == "table" then table.clone(latest) else {}
          end
        end
      end
      return nil
    end
    local function saveField(matcher, field, nextValue)
      local changed = currentRules()
      local prior = changed and changed[matcher]
      if prior == nil then return end
      local rule = if type(prior) == "table" then table.clone(prior) else {}
      if type(prior) == "string" then
        for _, f in ipairs(fields) do
          if f.type ~= "number" and table.find(list(f.choices), prior) then rule[f.name] = prior end
        end
      end
      rule[field.name] = nextValue
      changed[matcher] = if next(rule) then rule else nil
      st.mapEdit = nil
      set(opt, changed)
    end
    local function remove(matcher)
      local changed = currentRules()
      if not changed then return end
      changed[matcher] = nil
      st.mapEdit = nil
      set(opt, changed)
    end
    for _, matcher in ipairs(names) do
      local rule = m[matcher]
      local cells = {}
      local edit = st.mapEdit
      local editor = nil
      local advanced = false
      for _, f in ipairs(fields) do
        local choices = list(f.choices)
        local cur = if type(rule) == "table" then rule[f.name]
          elseif f.type ~= "number" and table.find(choices, rule) then rule else nil
        local label = tostring(f.label or f.name)
        local id = encode({ nk, matcher, f.name })
        if f.type == "number" then
          advanced = true
          cells[#cells + 1] = chip(id, (f.short or label) .. " " .. (cur == nil and "·" or tostring(cur)),
            edit ~= nil and edit.id == id, function()
              st.mapEdit = if edit and edit.id == id then nil else {
                id = id, option = nk, text = cur == nil and "" or tostring(cur), choices = #choices,
              }
              render()
            end, nil, "Edit " .. label)
          if edit and edit.id == id then
            local function apply(raw)
              if st.mapEdit ~= edit then return end
              local n = tonumber(raw)
              local base = f.min or 0
              if not n or n ~= n or math.abs(n) == math.huge or n < (f.min or -math.huge) or n > (f.max or math.huge) then
                edit.error = if f.min and f.max then string.format("Enter a number from %s to %s.", f.min, f.max) else "Enter a valid number."
              elseif f.step and f.step > 0 and math.abs((n - base) / f.step - math.round((n - base) / f.step)) > 1e-7 then
                edit.error = "Use increments of " .. tostring(f.step) .. "."
              else
                saveField(matcher, f, n)
                return
              end
              edit.text = raw
              render()
            end
            local buttons = {
              ui.input({ key = "map-number-" .. id, value = edit.text, placeholder = label, controlSize = "sm", flexGrow = 1,
                onChange = function(raw) edit.text = raw end, onSubmit = apply }),
              H.action("check", "Apply number", function() apply(edit.text) end),
              H.action("x", "Clear field", function() saveField(matcher, f, nil) end),
            }
            local parts = { ui.row({ gap = 6, align = "center" }, buttons) }
            if edit.error then parts[#parts + 1] = H.label(edit.error, 9.5, H.pal.warn, "medium", OW) end
            local presets = {}
            for _, choice in ipairs(choices) do
              if type(choice) == "number" then
                presets[#presets + 1] = chip(id .. ":" .. tostring(choice), tostring(choice), choice == cur,
                  function() apply(tostring(choice)) end)
              end
            end
            if #presets > 0 then parts[#parts + 1] = wrapRows(presets, 5) end
            editor = ui.column({ gap = 4 }, parts)
          end
        else
          cells[#cells + 1] = chip(opt.key .. ":" .. matcher .. ":" .. f.name,
            (f.short or f.name) .. " " .. (cur and tostring(cur) or "·"), cur ~= nil, function()
            local index = table.find(choices, cur) or 0
            saveField(matcher, f, choices[index + 1])
          end, nil, cur and tostring(cur) or (label .. ": default"))
        end
      end
      local title = H.label(matcher, 10, "on_surface", "bold", if advanced then OW - 45 else 110)
      local removeButton = H.iconButton("x", function() remove(matcher) end, false, "remove " .. matcher)
      if advanced then
        rows[#rows + 1] = ui.column({ gap = 4 }, {
          ui.row({ gap = 4, align = "center", tooltip = matcher }, { title, removeButton }),
          wrapRows(cells, 3),
          editor,
        })
      else
        table.insert(cells, 1, title)
        table.insert(cells, removeButton)
        rows[#rows + 1] = ui.row({ gap = 4, align = "center", tooltip = matcher }, cells)
      end
    end
    -- Add a discovered or typed name without replacing an existing rule.
    local function addMatcher(matcher)
      if matcher == "" then return end
      local changed = currentRules()
      if not changed or changed[matcher] ~= nil then return end
      local first = fields[1]
      if not first or not list(first.choices)[1] then return end
      changed[matcher] = { [first.name] = first.choices[1] }
      set(opt, changed)
    end
    local addRow = {}
    for _, name in ipairs(list(st.apps)) do
      if type(name) == "string" and m[name] == nil and #addRow < 4 then
        addRow[#addRow + 1] = chip(opt.key .. ":add:" .. name, "+ " .. name, false, function()
          addMatcher(name)
        end)
      end
    end
    table.insert(rows, ui.row({ gap = 6, align = "center" }, addRow))
    table.insert(rows, ui.row({ gap = 6, align = "center" }, {
      ui.input({ key = "map-" .. nk, placeholder = opt.placeholder or "app class", controlSize = "sm", flexGrow = 1,
        onChange = function(s) st.mapNew[nk] = s end,
        onSubmit = addMatcher }),
      H.action("plus", "add app", function()
        local s = st.mapNew[nk] or ""
        addMatcher(s)
      end),
    }))
    return ui.column({ gap = 5 }, rows)
  end
  -- A page can add an editor before the compact panel supports it.
  return H.action("external-link", "Edit in " .. windowName(pg), function() openStudio(pg, opt.key) end)
end

-- Color-list drafts share Studio's renderer and bounded image cache. Finish
-- one request before starting the latest draft for the currently visible row.
local function candidateImage(page, opt)
  local preview = opt.preview
  if opt.type ~= "text" or textFormat(opt) ~= "color-list" or type(preview.argv) ~= "table" then return nil end
  local key = page.id .. ":" .. opt.key
  local draft = parseText(opt, st.text[key] or "", "color-list")
  if not draft then return nil end
  local json = encode(draft)
  local subject = (shownModel().mtime or "") .. ":" .. key .. ":" .. json
  local cached = st.candidate
  if cached and cached.subject == subject then return cached.image end
  if cached and cached.busy then return cached.image end
  local request = { subject = subject, busy = true, image = cached and cached.image }
  st.candidate = request
  local started = noctalia.runAsync({ "python3", "-IB", HELPER, "candidate", "--file", page.file,
    "--section", tostring(st.section), "--key", opt.key, "--json", json }, H.guarded("candidate preview", function(r)
    if st.candidate ~= request then return end
    local data = decode(r.stdout)
    request.busy = false
    request.image = data and data.image
    st.candidateRevision = (st.candidateRevision or 0) + 1
    if open then render() end
  end))
  if not started then request.busy, request.image = false, nil end
  return request.image
end

local function optionPreviewSize(opt, page)
  if type(opt.preview) ~= "table" or type(opt.preview.image) ~= "string" or st.lean or #choicesOf(opt) > 0 then return end
  if opt.preview.large == true then return OW, 140 end
  if page and page.id == "topshelf" then return OW, 22 end
  return 160, 90
end

-- an option: its title (+ where the value comes from), its help line, its control. `i` keys it ("opt-i") so the
-- keyboard cursor can bring it into view; the cursor shows as a glowing accent rail on its left once the keys are used
local function cursorMessage(pg, opt)
  return if pg and pg.id == "fit" and opt.key == "look" then st.cursorMessage or "" else ""
end

local function optionRow(opt, i, last)
  local _, from = value(opt)
  local pg = curPage()
  -- children built with inserts: a nil in the middle of a child list breaks the tree ("node is not a table")
  local here = st.kbd and st.cursor == i
  local kids = { ui.row({ gap = 6, align = "center" }, {
    H.label((if here then "›  " else "") .. tostring(opt.label or opt.key), 11, "on_surface", "bold", OW - 110),
    ui.spacer({ flexGrow = 1 }),
    H.label(from, 8.5, if from == "this machine" then H.pal.accent else "on_surface_variant", "bold"),
  }) }
  if opt.help and opt.map_target ~= "output" then
    local mapHelp = opt.type == "map" and type(opt.fields) == "table"
    table.insert(kids, ui.label({ text = tostring(opt.help), fontSize = 9, color = "on_surface_variant",
      fontWeight = "medium", maxWidth = OW, maxLines = if mapHelp then 3 else 1 }))
  end
  local progress = cursorMessage(pg, opt)
  if progress ~= "" then
    table.insert(kids, H.label(progress, 9.5, if st.cursorFailed then H.pal.warn else H.pal.accent, "medium", OW))
  end
  table.insert(kids, control(opt))
  local previewWidth, previewHeight = optionPreviewSize(opt, pg)
  if previewHeight then
    local pv = opt.preview
    local source = pv.loop or pv.anim or pv.animation
    local key = opt.key .. ":preview"
    local loop = st.tileLoop
    local image = ui.image({
      path = if loop and loop.key == key and loop.image then loop.image else candidateImage(pg, opt) or pv.image,
      width = previewWidth, height = previewHeight, fit = "contain", radius = 2,
    })
    if type(source) == "string" then
      local hover = loopHover(key, source)
      if H.TEST then H.hovers[key] = hover end
      image = ui.row({ key = key, width = previewWidth, height = previewHeight, onHover = hover }, { image })
    end
    table.insert(kids, image)
  end
  if H.PROBE and last then
    -- scroll test (test/scroll-test.sh): green at the last option's top, cyan at its bottom; both on screen = the
    -- whole last option is visible
    table.insert(kids, 1, ui.row({ gap = 0, height = 3 }, { ui.box({ width = 3, height = 3, fill = "#00ff00" }) }))
    table.insert(kids, ui.row({ gap = 0, height = 3 }, { ui.box({ width = 3, height = 3, fill = "#00ffff" }) }))
  end
  -- Reserve the cursor gutter on every row so keyboard navigation keeps the controls aligned.
  return ui.row({ key = "opt-" .. tostring(i), gap = 5, align = "stretch" }, {
    ui.box({ width = 3, fill = if here then "on_surface" else "#00000000", softness = 1 }),
    ui.column({ gap = 5, flexGrow = 1 }, kids),
  })
end

-- ------------------------------------------------------------------------------------------------ height estimate
-- Noctalia tells a script nothing about layout, and the scroll body reports its extent only once it scrolls. Before
-- that, this rough estimate (units) decides whether the bottom edge says "more", whether the tabs stay pinned and
-- how far Page Up/Down move the cursor. Biased low: when unsure the edge stays quiet (Noctalia's thumb still shows).
local CHIP_H, ROW_GAP = 28, 6
local function rowsOf(n, per) return math.max(1, math.ceil(n / math.max(1, per))) end
local function rowsH(n, h) return n * h + (n - 1) * ROW_GAP end
local TILE_OPT = 15 + 17 + 5 + rowsH(2, TILE_H + 33)     -- a two-row tile grid with its title and help
local function estControl(opt, m)
  local canTry = st.live ~= nil or (type(m.try) == "table" and opt.try ~= false)
  local v = value(opt)
  local t = opt.type
  local cs = choicesOf(opt)
  if t == "toggle" then return CHIP_H end
  if t == "number" then return 30 end
  if t == "slider" or t == "action" then return 32 end
  if t == "readonly" then return 26 end
  if t == "text" then return 32 + (if opt.min_items and opt.max_items then 60 else 0) + (if #cs > 0 then rowsH(rowsOf(#cs, 3), TILE_H + 33) + ROW_GAP else 0) end
  if t == "choice" then
    local loading = opt.choices_from and st.dyn[m.key .. ":" .. tostring(opt.key)] ~= "done"
    -- still loading: a declared tile grid is planned at its full first view, so the layout doesn't change when it lands
    if loading and opt.layout ~= "tiles" then return 14 end
    local n = if loading then 6 else #cs
    if isTiles(opt) then
      local large = type(opt.tiles) == "table" and opt.tiles.size == "large"
      local strip = type(opt.tiles) == "table" and opt.tiles.size == "strip"
      local per = math.clamp(math.floor(tonumber(type(opt.tiles) == "table" and opt.tiles.per_view or nil) or (if large then 12 else 6)), 2, 48)
      local shown = math.min(n, per)
      local h = rowsH(rowsOf(shown, if strip then 1 elseif large then 2 else 3), (if strip then 32 elseif large then LARGE_H else TILE_H) + 33)
      return h + (if n > per then ROW_GAP + 30 else 0)
    end
    return rowsH(rowsOf(n, if canTry then 2 elseif n > 3 then 4 else 3), if canTry then 30 else CHIP_H)
  end
  if t == "multi" then return rowsH(rowsOf(#cs, 5), CHIP_H) end
  if t == "pool" then return rowsH(rowsOf(#cs, 3), if isTiles(opt) then TILE_H + 33 else 30) + ROW_GAP + 12 end
  if t == "order" then
    local nl = if type(v) == "table" then #v else 0
    local avail = #cs - nl
    return rowsH(rowsOf(nl, 5), 30) + (if avail > 0 then ROW_GAP + rowsH(rowsOf(avail, 6), CHIP_H) else 0)
  end
  if t == "map" and opt.map_target == "output" then
    return TILE_H + 33 + 3 * (CHIP_H + 5) + (if st.outputView.adding then 37 else 0)
  end
  if t == "map" and type(opt.entries) == "table" then return rowsH(rowsOf(#opt.entries, 3), CHIP_H) end
  if t == "map" then
    local n = 0
    if type(v) == "table" then for _ in pairs(v) do n += 1 end end
    local fields = list(opt.fields)
    local row = 35
    for _, field in ipairs(fields) do
      if field.type == "number" then row += rowsH(rowsOf(#fields, 3), CHIP_H) + 4; break end
    end
    local edit = st.mapEdit
    local extra = if edit and edit.option == curPage().id .. ":" .. opt.key
      then 36 + (if edit.choices > 0 then rowsH(rowsOf(edit.choices, 5), CHIP_H) + 4 else 0)
        + (if edit.error then 16 else 0)
      else 0
    return n * row + CHIP_H + 5 + 32 + extra
  end
  return 14
end
local function estOption(opt, m)
  local _, previewHeight = optionPreviewSize(opt, curPage())
  local helpH = if opt.type == "map" and type(opt.fields) == "table" then 36 else 12
  return 15 + (if opt.help then helpH + 5 else 0) + 5 + estControl(opt, m) +
    (if previewHeight then previewHeight + 5 else 0) +
    (if cursorMessage(curPage(), opt) ~= "" then 17 else 0)
end
local NAV_H = 30 + 10 + 30          -- the page rail and the section rail
local function estBody(m, withNav)
  local h = 16 + 22 + 11            -- scroll padding, card frame, caption
  if m.section.collapsed then h += 40 end
  for _, opt in ipairs(sectionOptions(m)) do h += 12 + estOption(opt, m) end
  if withNav then h += 10 + NAV_H end
  return h
end
local function estPinned(withNav)
  -- header, footer, the two scroll edges, the stage gaps between the blocks (+ the slack measured in the bed: frames
  -- and labels run a little taller than their nominal sizes)
  local h = 40 + CHIP_H + 2 * H.EDGE_H + 10 * 2 + 12
  if withNav then h += 10 + NAV_H end
  return h
end

-- what the body can show (units). The tabs stay pinned when every option of the page fits in what is left (the
-- index says whether the page has tile grids, so all of its sections look alike); otherwise they scroll with the
-- options (Home or Tab brings them back), so a two-row tile grid can be seen whole on a 1280 x 720 screen.
local function layoutPlan(pg, m)
  local avail = H.panelH(680)   -- plugin.toml max_height
  local tallest = if pg and pg.tiles then TILE_OPT else 0
  for _, opt in ipairs(sectionOptions(m)) do tallest = math.max(tallest, estOption(opt, m)) end
  local actionHeight = if m and (type(m.drop) == "table" or st.activeTry[pg.id]) then CHIP_H + 10 else 0
  if m and type(m.live_preview) == "table" then actionHeight += if st.live then 91 else CHIP_H + 10 end
  local pinned = avail - estPinned(true) - actionHeight
  local pinNav = pinned >= 160 and tallest + 16 + 22 + 11 + 12 <= pinned
  return pinNav, avail - estPinned(pinNav) - actionHeight
end

-- ------------------------------------------------------------------------------------------------ memo
-- memoized subtrees (option rows, the tab rails): rebuilt only when what they show changes
local memo = {}
local function memoized(key, sig, build)
  local e = memo[key]
  if e and e.sig == sig then
    local ks = H.keysSig(e.keys)
    if ks ~= nil and ks == e.ks then return e.tree end
  end
  H.collectBegin()
  local ok, tree = pcall(build)
  local keys = H.collectEnd()
  if not ok then error(tree, 0) end
  memo[key] = { sig = sig, keys = keys, ks = H.keysSig(keys), tree = tree }
  return tree
end
local function isMemo(key, sig)
  local e = memo[key]
  return e ~= nil and e.sig == sig and H.keysSig(e.keys) == e.ks
end
local function forget() memo = {} end

-- what an option row shows, as a string: its value and where it comes from, the cursor, its tile page, its dynamic
-- choices, the running apps (map), the text field's seed
local function rowSig(pg, m, opt, i, last)
  local v, from = value(opt)
  local dk = m.key .. ":" .. tostring(opt.key)
  local edit = st.mapEdit
  local mapSig = if edit and edit.option == pg.id .. ":" .. opt.key then edit.id .. (edit.error or "") else ""
  if opt.map_target == "output" then
    local facts = st.facts[pg.file]
    mapSig = encode(st.outputView) .. tostring(facts and facts.values ~= nil) .. tostring(facts and facts.error)
  end
  return table.concat({ encode(v), from, mapSig, tostring(st.kbd and st.cursor == i), tostring(last), tostring(m.try ~= nil), tostring(st.live ~= nil),
    tostring(st.lean), cursorMessage(pg, opt),
    tostring(st.tilePage[pg.id .. ":" .. tostring(opt.key)] or 0), tostring(st.dyn[dk]), tostring(#choicesOf(opt)),
    tostring(opt._current), tostring(st.textError[pg.id .. ":" .. tostring(opt.key)]), tostring(#list(st.apps)), tostring(H.PROBE), tostring(st.text[pg.id .. ":" .. tostring(opt.key)]),
    tostring(st.drag and st.drag[pg.id .. ":" .. tostring(opt.key)]),
    tostring(type(opt.preview) == "table" and opt.preview.argv and st.candidateRevision),
    tostring(st.tileLoop and st.tileLoop.option == opt.key and st.tileLoop.image), encode(pickValue(opt)), m.mtime or "", tostring(st.textRevision[pg.id .. ":" .. tostring(opt.key)]) }, "|")
end

local function resetScroll()
  st.confirm, st.tileLoop, st.dragDraft = nil, nil, nil
  st.drag, st.mapEdit, st.outputView = nil, nil, {}
  st.cursor, st.kbd, st.reveal, st.off, st.maxOff, st.bottomRev = 0, false, "", 0, nil, nil
  st.activeOption = nil
  forget()   -- H.opened() follows a page change: the test bed's press registry is rebuilt with the rows
end

-- ------------------------------------------------------------------------------------------------ tab rails
-- One row of tabs that scrolls sideways when it doesn't fit (Wallpapers' five long section names; a catalog of
-- dozens of pages): fixed tab widths (so the overflow is exact), the row clipped and offset, chevrons at both ends
-- with a smoked fade where tabs continue, the selected tab always brought into view, Ctrl+Tab / Ctrl+Shift+Tab
-- (sections) and Ctrl+Page Down / Up (pages). Noctalia 5.6's plugin API has no horizontal scroll container (no wheel
-- for a row), so the wheel doesn't move it (REQUESTS.md asks upstream for ui.scroll orientation).
local RAIL_GAP = 6
local function tabW(label, glyph)
  return math.clamp(math.floor(34 + (if glyph then 20 else 0) + 6.6 * #tostring(label)), 64, 210)
end
local function railTab(key, label, glyph, on, w, onClick, tip, section)
  local click = H.target(key, onClick)
  local kids = {}
  if glyph then table.insert(kids, ui.glyph({ name = glyph, size = 13, color = if on then H.pal.accent else "on_surface_variant" })) end
  table.insert(kids, H.label(tostring(label), 10, if on then "on_surface" else "on_surface_variant", if on then "bold" else "medium",
    w - 26 - (if glyph then 20 else 0)))
  -- keyed by tab and state: a node reused positionally across selected / unselected / off-screen kept stale sizes
  return H.frame({ key = "tab-" .. key .. (if on then "-on" else ""), w = w, h = 28, cut = 6, tooltip = tip, cuts = { tl = true, br = true }, ew = 1, row = true, padH = 3, gap = 6,
    justify = "start", fill = if on then core.alpha(H.pal.accent, if section then 0.22 else 0.09) else "surface_container/0.12",
    edge = if on then core.alpha(H.pal.accent, if section then 0.65 else 0.34) else "outline_variant/0.30",
    lead = if on then H.pal.accent else "outline_variant/0.40", glow = if on then 1.5 else 1, onClick = click }, kids)
end
local function railFade(left)
  local steps = {}
  for i = 1, 5 do
    local a = if left then 0.62 - (i - 1) * 0.13 else 0.10 + (i - 1) * 0.13
    steps[i] = ui.box({ width = 4, height = 28, fill = "surface/" .. string.format("%.2f", a) })
  end
  return ui.row({ gap = 0, width = 20, height = 28 }, steps)
end
-- tabs = { { key, label, glyph, tip, onClick } }, sel = the selected index
local function rail(id, tabs, sel)
  local ws, total = {}, 0
  for i, t in ipairs(tabs) do ws[i] = tabW(t.label, t.glyph); total += ws[i] + (if i > 1 then RAIL_GAP else 0) end
  local overflow = total > W + 0.5
  local viewW = if overflow then W - 2 * (30 + 4) - 0.02 else W
  local maxOff = math.max(0, total - viewW)
  local off = math.clamp(st.railOff[id] or 0, 0, maxOff)
  -- bring the selected tab into view when the selection changed (the chevrons may move it away afterwards)
  if st.railSel[id] ~= sel then
    st.railSel[id] = sel
    local x = 0
    for i = 1, sel - 1 do x += ws[i] + RAIL_GAP end
    local w = ws[sel] or 0
    -- clear of the edge fades (20 units)
    if x - 20 < off then off = x - 20 elseif x + w + 20 > off + viewW then off = x + w + 20 - viewW end
    off = math.clamp(off, 0, maxOff)
  end
  st.railOff[id] = off
  -- only the tabs in or near the visible window are drawn; the rest are invisible boxes of their exact width (a
  -- catalog of dozens of pages would otherwise rebuild every chamfered tab on each switch)
  local nodes, x = {}, 0
  for i, t in ipairs(tabs) do
    if x + ws[i] < off - 60 or x > off + viewW + 60 then nodes[i] = ui.box({ key = "tab-" .. t.key .. "-away", width = ws[i], height = 28 })
    else nodes[i] = railTab(t.key, t.label, t.glyph, i == sel, ws[i], t.onClick, t.tip, id == "sections") end
    x += ws[i] + RAIL_GAP
  end
  local strip = ui.row({ gap = RAIL_GAP, height = 28, translateX = -off }, nodes)
  if not overflow then return ui.row({ gap = 0, width = W, height = 28 }, { strip }) end
  local step = viewW * 0.75
  -- the fades are painted over the clipped strip's ends (0.01-wide holders + paint-only offsets: no layout change),
  -- only where tabs continue
  local view = { ui.row({ gap = 0, width = viewW, height = 28, clip = true }, { strip }) }
  view[2] = ui.row({ gap = 0, width = 0.01, height = 28, opacity = if off > 0.5 then 1 else 0, translateX = -viewW }, { railFade(true) })
  view[3] = ui.row({ gap = 0, width = 0.01, height = 28, opacity = if off < maxOff - 0.5 then 1 else 0, translateX = -20.01 }, { railFade(false) })
  return ui.row({ gap = 4, width = W, height = 30, align = "center" }, {
    H.iconButton("chevron-left", function() st.railOff[id] = math.max(0, off - step); render() end, false, id .. " scroll left"),
    ui.row({ gap = 0, height = 28 }, view),
    H.iconButton("chevron-right", function() st.railOff[id] = math.min(maxOff, off + step); render() end, false, id .. " scroll right"),
  })
end

local function goPage(i)
  if st.index == nil or st.index[i] == nil then return end
  if st.index[i].id ~= st.pageId then stopLive() end
  st.openPageRequest = nil
  st.page, st.pageId, st.section = i, st.index[i].id, 1
  resetScroll(); H.opened()
  local m = curModel()
  ensureSection(m and m.after_try ~= nil)
  refreshCursorProgress()
end
local function goSection(i)
  st.section = i
  resetScroll(); ensureSection()
  refreshCursorProgress()
end

-- ------------------------------------------------------------------------------------------------ render
local renderBody
local clock = if type(os) == "table" and os.clock then os.clock else function() return noctalia.nowMs() / 1000 end
local stats = { n = 0, worst = 0 }
render = function()
  if not open then return end
  local t0 = clock()
  H.guard("render", renderBody)
  local ms = (clock() - t0) * 1000
  stats.n += 1
  stats.worst = math.max(stats.worst, ms)
  -- a slow render (wall time, so a loaded machine counts too): build the rest of this open in smaller chunks
  if ms > 15 then st.lean = true end
  if sys.TEST and ms > 8 then noctalia.log(string.format("topshelf customize render %.1f ms", ms)) end
end

local function pageActions(m, pg)
  if not m then return nil end
  local actions = {}
  if type(m.drop) == "table" then
    table.insert(actions, H.action("folder-plus", "Add files…", function()
      pickFiles("drop", st.cursor, function(paths)
        local argv = {}
        for _, arg in ipairs(m.drop) do
          if arg == "{paths}" then
            for _, path in ipairs(paths) do table.insert(argv, path) end
          else
            table.insert(argv, arg)
          end
        end
        table.insert(queue, { argv = argv, key = "add files", libraryPage = pg })
        runNext()
      end)
    end))
  end
  local after = m.after_try
  if type(after) == "table" and st.activeTry[pg.id] and not st.preview then
    table.insert(actions, ui.spacer({ flexGrow = 1 }))
    local function decide(action)
      if st.busy > 0 or st.preview or st.dialog or not st.activeTry[pg.id] then return end
      st.note = nil
      table.insert(queue, { argv = after[action], key = action, done = function() st.activeTry[pg.id] = false end })
      runNext()
      render()
    end
    if type(after.keep) == "table" then
      table.insert(actions, H.action("check", "Keep", function() decide("keep") end))
    end
    if type(after.revert) == "table" then
      table.insert(actions, H.action("arrow-back-up", "Go back", function() decide("revert") end))
    end
  end
  if #actions > 0 then return ui.row({ gap = 8, align = "center" }, actions) end
  return nil
end

local function liveRow(m)
  if not m or type(m.live_preview) ~= "table" then return nil end
  local live = st.live
  if not live then
    return H.action("eye", "Live preview", function()
      st.live = { argv = m.live_preview, id = "panel-" .. tostring(math.floor(nowMs())), frames = {} }
      liveDraft("", nil, false)
      render()
    end)
  end
  return ui.row({ gap = 12, height = 81, align = "center" }, {
    if live.image then ui.image({ path = live.image, width = 144, height = 81, fit = "contain" })
      else H.label(live.note or "Starting the preview…", 10, "on_surface_variant", "medium", 144),
    H.action("x", "Close live preview", function() stopLive(); render() end),
  })
end

local function footerRow(m, pg)
  local facts = pg and st.facts[pg.file]
  local opts = sectionOptions(m)
  local opt = opts[st.activeOption or 1]
  local foot = if st.busy > 0 then "applying..." elseif st.note then st.note
    elseif facts and facts.error then facts.error
    elseif m and m.error then m.error
    elseif opt and opt.map_target == "output" then "Changes apply to the selected connector."
    elseif pg and pg.id == "longboard" then "Pick a Deck to change your whole desktop."
    elseif pg and pg.id == "boot" then pg.subtitle or ""
    else ""
  local warn = st.note ~= nil or (m ~= nil and m.error ~= nil) or (facts and facts.error ~= nil)
  return ui.row({ gap = 8, align = "center" }, {
    ui.label({ text = foot, fontSize = 9.5, fontWeight = "medium", color = if warn then H.pal.warn else "on_surface_variant",
      maxWidth = W - 162, maxLines = 3 }),
    ui.spacer({ flexGrow = 1 }),
    H.action("restore", "machine defaults", function()
      if m == nil or st.preview or st.dialog or st.confirm then return end
      if st.busy > 0 or #queue > 0 then return end
      if STUDIO_SAVES[pg.id] then openStudio(pg); return end
      st.note = nil
      -- Studio knows where every setting is kept, so its reset and this one put back the same things.
      table.insert(queue, { argv = { "bro", "studio", "defaults", pg.id }, key = "machine defaults", file = pg.file })
      runNext()
      render()
    end),
  })
end

-- a skeleton line while something loads (fixed height, no layout jump when the real row replaces a placeholder of
-- the same estimate)
local function skeleton(h, text)
  return ui.column({ gap = 4, height = math.max(14, h) }, {
    H.label(text or "", 9.5, "on_surface_variant", "medium"),
    ui.box({ height = 2, width = OW * 0.6, fill = "outline_variant/0.25" }),
  })
end

renderBody = function()
  local pg = curPage()
  local studio = pg and H.action("external-link", "Open in " .. windowName(pg), function() openStudio(pg) end)
  local header = H.header("Customize", "BrOS · HyprBro", W, studio)
  -- safe mode: after repeated trips, a minimal view with a retry (never a loop of failing renders)
  if st.safe then
    panel.render(H.stage({ header,
      H.card({ H.caption("hold up"), H.label(st.note or "Customize tripped a few times - it stopped to stay responsive.", 10.5, H.pal.warn, "bold", W - 40),
        H.action("refresh", "try again", function() st.safe, st.trips, st.note = false, {}, nil; st.models = {}; st.dyn = {}; forget(); requestIndex(); ensureSection(true); render() end) }, { gap = 10 }),
    }, { gap = 10, width = W }))
    return
  end
  if pg == nil then
    local msg = st.indexErr or "loading the pages..."
    panel.render(H.stage({ header, H.card({ skeleton(40, msg) }, { gap = 8 }), footerRow(nil, nil) }, { gap = 10, width = W }))
    return
  end
  local m = shownModel() or curModel()
  local secTitles = list(pg.sections)
  -- the rails
  local pageRail = memoized("rail-pages", table.concat({ st.page, #st.index, st.indexSig or "", tostring(st.railOff.pages), tostring(st.railSel.pages) }, "|"), function()
    local ptabs = {}
    for i, p in ipairs(st.index) do
      ptabs[i] = { key = "page:" .. tostring(p.id), label = p.title, glyph = p.icon or "settings", tip = p.subtitle,
        onClick = function() goPage(i); render() end }
    end
    return rail("pages", ptabs, st.page)
  end)
  local sectionRail = memoized("rail-sections", table.concat({ st.page, st.section, st.indexSig or "", tostring(st.railOff.sections), tostring(st.railSel.sections) }, "|"), function()
    local stabs = {}
    for i, t in ipairs(secTitles) do
      stabs[i] = { key = "section:" .. tostring(i) .. ":" .. tostring(t), label = t, onClick = function() goSection(i); render() end }
    end
    return rail("sections", stabs, st.section)
  end)
  local nav = ui.column({ gap = 10 }, { pageRail, sectionRail })
  local pinNav, viewH = layoutPlan(pg, m)

  -- the scroll body: the section's options (and the tabs when they can't stay pinned)
  local body = { H.scrollTop() }
  if not pinNav then body[#body + 1] = nav end
  local below = false
  if m == nil then
    body[#body + 1] = H.card({ H.caption(secTitles[st.section] or ""), skeleton(60, "loading...") }, { gap = 12, key = "section-loading" })
  else
    local sec = m.section
    local rows = { H.caption(sec.title or secTitles[st.section] or "") }
    local hidden = sectionHidden(m)
    if sec.collapsed then
      rows[#rows + 1] = H.action(if hidden then "chevron-down" else "chevron-up",
        if hidden then "Show advanced options" else "Hide advanced options", function()
          st.expanded[m.key] = hidden
          resetScroll()
          render()
        end)
    end
    local opts = sectionOptions(m)
    local nOpts = #opts
    -- a first build of a big section is spread over frames: rows not built yet this frame are placeholders
    local deadline = clock() + (if st.lean then 0.004 else 0.010)
    st.pending = false
    for i, opt in ipairs(opts) do
      opt._idx = i
      local key, sig = pg.id .. "/" .. st.section .. "/" .. i, rowSig(pg, m, opt, i, i == nOpts)
      if isMemo(key, sig) or clock() < deadline then
        rows[#rows + 1] = memoized(key, sig, function() return optionRow(opt, i, i == nOpts) end)
      else
        st.pending = true
        rows[#rows + 1] = ui.row({ key = "opt-" .. tostring(i), gap = 0 }, { skeleton(estOption(opt, m), tostring(opt.label or "")) })
      end
    end
    if nOpts == 0 and not hidden then rows[#rows + 1] = H.label(m.error or "nothing to set here", 10, "on_surface_variant", "medium") end
    -- keyed per page/section: a positionally reused card kept the previous section's height
    body[#body + 1] = H.card(rows, { gap = 12, key = "section-" .. tostring(pg.id) .. "-" .. st.section,
      fill = core.alpha(core.mix("#161820", H.pal.accent, 0.055), 0.76), border = core.alpha(H.pal.accent, 0.32) })
    if st.maxOff ~= nil then below = st.off < st.maxOff - 1
    else
      -- (the estimate can be for the wrong output: Noctalia reports the focused output, not the panel's, so it only
      -- speaks up when the page is clearly taller)
      below = estBody(m, not pinNav) > viewH * 1.25 + 24
    end
  end
  local scroller = ui.column({ gap = 0, flexGrow = 1 }, {
    H.scrollEdge(W, st.off > 1, false),
    -- keyed per page, section and open: a new view or a reopened panel starts at the top (Noctalia may reuse a
    -- panel surface that was still closing, with its scroll offset)
    H.scroll({ key = "body-" .. tostring(pg.id) .. "-" .. st.section .. "-" .. tostring(st.openGen or 0), reveal = st.reveal, bottomRev = st.bottomRev,
      onScroll = "onBodyScroll" }, body),
    H.scrollEdge(W, below, true),
  })
  local kids = { header }
  if pinNav then kids[#kids + 1] = nav end
  kids[#kids + 1] = scroller
  local grow = #kids
  local actions = pageActions(m, pg)
  if actions then kids[#kids + 1] = actions end
  local live = liveRow(m)
  if live then kids[#kids + 1] = live end
  local confirm = st.confirm
  if confirm then
    kids[#kids + 1] = H.card({
      H.label(confirm.text, 11, H.pal.warn, "bold", W - 24),
      ui.row({ gap = 8 }, {
        H.action("x", "Cancel", function() st.confirm = nil; render() end),
        H.action("check", "Confirm", function()
          if st.confirm ~= confirm then return end
          st.confirm = nil
          confirm.apply()
        end, H.pal.warn),
      }),
    }, { gap = 6 })
  end
  kids[#kids + 1] = footerRow(m, pg)
  panel.render(H.stage(kids, { gap = 10, width = W, grow = grow }))
  if st.pending then panel.setNeedsFrameTick(true) end
end
H.bind(panel, function() render() end)

-- ------------------------------------------------------------------------------------------------ containment
-- any error in a handler, a render or a helper callback lands here (lib/house.luau M.guard): note it, rebuild the
-- section from scratch, and if it keeps happening stop in a minimal safe view instead of failing again and again
H.onError = function(where, err)
  local t = nowMs()
  local recent = {}
  for _, x in ipairs(st.trips) do if t - x < 60000 then recent[#recent + 1] = x end end
  recent[#recent + 1] = t
  st.trips = recent
  local budget = string.find(tostring(err), "CPU budget", 1, true) ~= nil
  if budget then st.lean = true end
  st.note = if budget then "that took a while - building it lighter" else "that page tripped - rebuilt it"
  forget()
  local pg = curPage()
  if pg then st.models[modelKey(pg)] = nil end
  st.loading = {}
  if #recent >= 4 then st.safe = true end
  if open then
    if where ~= "render" and where ~= "frame" then H.guard("render-after-error", renderBody)
    else panel.setNeedsFrameTick(true); st.pending = true end
    ensureSection()
  end
end

local function loadApps()
  noctalia.runAsync({ "python3", "-I", HELPER, "apps", if sys.FAKE() then "--fake" else "--real" }, H.guarded("apps", function(r)
    local d = decode(r.stdout)
    st.apps = if d then list(d.apps) else {}
    if open then render() end
  end))
end

-- ------------------------------------------------------------------------------------------------ callbacks
-- the body reports its offset whenever it moves (wheel, touchpad, drag, a reveal, a jump): the edges become exact
function onBodyScroll(offset, maxOffset)
  H.guard("scroll", function()
    local off, mx = tonumber(offset) or 0, tonumber(maxOffset) or 0
    if sys.TEST and math.abs(off - st.off) > 40 then noctalia.log(string.format("topshelf customize scrolled %.0f -> %.0f (max %.0f) reveal=%s gen=%s", st.off, off, mx, st.reveal, tostring(st.openGen))) end
    local was = { st.off > 1, st.maxOff ~= nil and st.off < st.maxOff - 1 }
    st.off, st.maxOff = off, mx
    if was[1] ~= (off > 1) or was[2] ~= (off < mx - 1) then render() end
  end)
end

-- keyboard (capture_keys in plugin.toml): Up/Down move the option cursor and the body follows it; Page Up/Down move it
-- by about a screen; Home/End go to the top/the end; Ctrl+Tab / Ctrl+Shift+Tab the next/previous section, Ctrl+Page
-- Down/Up the next/previous page. Tab/Shift+Tab still walk every control (the host scrolls the focused one into
-- view) and Enter/Space press it.
local function pageStep(dir)
  local pg, m = curPage(), shownModel()
  if m == nil then return st.cursor end
  local opts = sectionOptions(m)
  local _, viewH = layoutPlan(pg, m)
  local budget, i = viewH * 0.8, st.cursor
  repeat
    local nxt = i + dir
    if nxt < 0 or nxt > #opts then break end
    budget -= (if nxt == 0 then 30 else 12 + estOption(opts[nxt], m))
    i = nxt
  until budget <= 0
  return i
end

local function key(c)
  local pg, m = curPage(), shownModel()
  local nSec = if pg then #list(pg.sections) else 0
  if c == "ctrl+tab" then if nSec > 0 then goSection(st.section % nSec + 1) end; render(); return end
  if c == "ctrl+shift+tab" or c == "ctrl+shift+iso_left_tab" then if nSec > 0 then goSection((st.section - 2) % nSec + 1) end; render(); return end
  if c == "ctrl+page_down" then if st.index then goPage(st.page % #st.index + 1) end; render(); return end
  if c == "ctrl+page_up" then if st.index then goPage((st.page - 2) % #st.index + 1) end; render(); return end
  local n = #sectionOptions(m)
  local was = st.cursor
  if c == "down" then st.cursor = math.min(n, st.cursor + 1)
  elseif c == "up" then st.cursor = math.max(0, st.cursor - 1)
  elseif c == "page_down" then st.cursor = pageStep(1)
  elseif c == "page_up" then st.cursor = pageStep(-1)
  elseif c == "home" then st.cursor = 0
  elseif c == "end" then st.cursor = n
  else return end
  st.kbd = true
  st.activeOption = if st.cursor > 0 then st.cursor else nil
  if st.cursor == 0 then
    -- the top: a fresh anchor each time so a repeated Home still moves after wheel scrolling
    st.topFlip = 1 - st.topFlip
    st.reveal = "top-" .. tostring(st.topFlip)
  else
    st.reveal = "opt-" .. tostring(st.cursor)
  end
  -- the end: also jump to the very bottom (the card's lower edge under the last option)
  if st.cursor == n and n > 0 and (c == "end" or was ~= n) then st.bottomRev = (st.bottomRev or 0) + 1 end
  if sys.TEST then noctalia.log(string.format("topshelf customize key %s cursor %d/%d reveal %s", c, st.cursor, n, st.reveal)) end
  render()
end
function onKey(chord, pressed)
  if not pressed or not open then return end
  H.guard("key", key, string.lower(tostring(chord)))
end

-- context (`bro customize PAGE[.SECTION]`, `panel-open hyprbro/topshelf:customize PAGE`): open on that page
local function openOn(context)
  local id, secN = string.match(context or "", "^([%w_%-]+)[%.:]?(%d*)$")
  if id == nil then return end
  -- (before the first index arrives the id is kept and selected when it lands)
  st.pageId, st.section = id, math.max(1, tonumber(secN) or 1)
  st.openPageRequest = id
  if st.index then
    for i, p in ipairs(st.index) do if p.id == id then st.page = i; break end end
  end
  resetScroll()
end

local function doOpen(context)
  open = true
  st.openGen = (st.openGen or 0) + 1
  st.note = nil
  st.safe = false
  st.lean = false
  st.expanded, st.facts, st.dirtyText, st.textError = {}, {}, {}, {}
  if st.preview and not st.preview.decisions then st.preview = nil end
  resetScroll()
  -- start at the top even if Noctalia reused a panel that was still closing (its scroll body keeps its offset)
  st.topFlip = 1 - st.topFlip
  st.reveal = "top-" .. tostring(st.topFlip)
  if sys.TEST then noctalia.log("topshelf customize open gen " .. tostring(st.openGen) .. " context " .. tostring(context)) end
  if context and context ~= "" then openOn(context); st.reveal = "top-" .. tostring(st.topFlip) end
  if st.restore then
    -- back from a preview: the same page and section, the tried option in view (and the cursor where it was)
    local r = st.restore
    st.restore = nil
    if r.dirtyText then st.dirtyText = r.dirtyText end
    st.note = r.note
    if r.page then openOn(r.page .. "." .. tostring(r.section)) end
    if r.idx and r.idx > 0 then st.cursor, st.kbd, st.reveal = r.idx, r.kbd, "opt-" .. tostring(r.idx) end
  end
  requestIndex()            -- async: refreshes the page list (cheap when nothing changed)
  ensureSection(true)       -- async: values may have changed since the last open
  loadApps()
  syncPicks()
  H.opened()
  refreshCursorProgress()
  render()
end
function onOpen(context) H.guard("open", doOpen, context) end
function onClose()
  open = false
  noctalia.setUpdateInterval(3600000)
  st.confirm, st.tileLoop, st.dragDraft = nil, nil, nil
  st.drag, st.mapEdit, st.outputView = nil, nil, {}
  stopLive()
end
function onFrameTick()
  if not open then return end
  H.guard("frame", function()
    H.tick()
    local now = nowMs()
    local changed = false
    if st.dragDraft and now >= (st.nextDrag or 0) then
      local draft = st.dragDraft
      st.nextDrag, st.dragDraft = now + 32, nil
      liveDraft(draft.key, draft.value, false)
      -- The native slider tracks the drag. The preview callback repaints the image and readout together.
      changed = st.live == nil
    end
    local loop = st.tileLoop
    if loop and loop.frames and now >= loop.next then
      loop.image = loop.frames[loop.frame]
      loop.frame = loop.frame % #loop.frames + 1
      loop.next = now + 100
      changed = true
    end
    local live = st.live
    if live and live.frames and live.frame and live.frame < #live.frames and now >= live.next then
      live.frame += 1
      live.image = live.frames[live.frame]
      live.next = now + 45
      changed = true
    end
    if changed or st.pending then render() end
    local liveMoving = live and live.frames and live.frame and live.frame < #live.frames
    if st.pending or st.dragDraft or (loop and loop.frames) or liveMoving then panel.setNeedsFrameTick(true) end
  end)
end

local function ipc(event, payload)
  if event == "ping" then return end   -- Pulse's health check (an unhealthy runtime can't answer it)
  if not H.TEST then return end
  if event == "press-all" then H.pressAll()
  elseif event == "press" then H.press(payload) elseif event == "hover" then H.hoverSim(payload)
  elseif event == "page" then
    for i, p in ipairs(list(st.index)) do if p.id == payload then goPage(i); render() end end
  elseif event == "section" then goSection(tonumber(payload) or 1); render()
  -- test bed: the keys the panel captures (the headless bed's virtual keyboard may not reach the panel)
  elseif event == "key" then key(payload)
  -- test bed: provoke a failure inside a handler (recovery test)
  elseif event == "trip" then error("test trip: " .. tostring(payload))
  elseif event == "stats" then
    local parts = {}
    for k, e in pairs(H.timing) do parts[#parts + 1] = string.format("%s n=%d worst=%.1f mean=%.1f", k, e.n, e.worst, e.sum / math.max(1, e.n)) end
    table.sort(parts)
    noctalia.log(string.format("topshelf customize stats renders=%d worst=%.1f ms trips=%d lean=%s safe=%s | %s", stats.n, stats.worst, #st.trips,
      tostring(st.lean), tostring(st.safe), table.concat(parts, " ; ")))
    stats.n, stats.worst = 0, 0
    H.timing = {}
  -- test bed: dump what the scroll test needs (cursor, options in the section, the body's reported extent)
  elseif event == "scroll-state" then
    local pg, m = curPage(), shownModel()
    local pinNav, viewH = layoutPlan(pg, m)
    if pg and pg.id == "longboard" and m then
      for _, opt in ipairs(sectionOptions(m)) do
        if opt.key == "name" then noctalia.log("topshelf customize deck-count " .. tostring(#choicesOf(opt))) end
      end
    end
    noctalia.log(string.format("topshelf customize scroll-state page=%s section=%d sections=%d options=%d hidden=%s cursor=%d off=%s max=%s pinNav=%s viewEst=%d bodyEst=%d",
      tostring(pg and pg.id), st.section, #list(pg and pg.sections), #sectionOptions(m), tostring(sectionHidden(m) == true), st.cursor,
      tostring(st.off), tostring(st.maxOff), tostring(pinNav), math.floor(viewH), if m then math.floor(estBody(m, not pinNav)) else 0))
  end
end
function onIpc(event, payload)
  -- test bed: an error outside every guard (five of these get the runtime disabled: the self-heal test)
  if H.TEST and event == "crash" then error("test crash outside the guards") end
  H.guard("ipc " .. tostring(event), ipc, event, payload)
end

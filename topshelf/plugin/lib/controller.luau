--!nonstrict
-- Bluetooth's controller page and the controller sentences both ask bro-controller which
-- connections are supported. The diagram is a layout preview, never a reading of live input.
local H = require("./house.luau")
local sys = require("./sys.luau")
local core = require("./core.luau")
local M = {}
local W = 356
local homeBro = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
local function text(t, color, lines)
  return ui.label({ text = t, fontSize = 10, color = color or "on_surface_variant",
    fontWeight = "medium", maxWidth = W - 36, maxLines = lines or 3 })
end
local function find(rows, key)
  for _, r in ipairs(rows or {}) do if r.key == key then return r end end
end
-- Linked connections share one row, kept under whichever was saved first.
local function owner(rows, key)
  for _, r in ipairs(rows or {}) do
    if r.key == key then return r end
    for _, alias in ipairs(r.aliases or {}) do if alias == key then return r end end
  end
end
local function choice(data, id)
  for _, c in ipairs(data.choices or {}) do if c.id == id then return c end end
end
local function preview(map, native)
  -- Left and right in this diagram refer to the player's right thumb.
  local function face(pos)
    local changed = map[pos] ~= native[pos]
    local c = if changed then H.pal.accent else "on_surface_variant"
    return H.frame({ w = 28, h = 28, cut = 9, gap = 0, ew = 1, row = true, justify = "center",
      fill = if changed then core.alpha(c, 0.20) else "surface_container/0.40",
      edge = if changed then core.alpha(c, 0.55) else "outline_variant/0.6", lead = c },
      { H.label(map[pos], 12, c, "heavy") })
  end
  local lines = {}
  for _, item in ipairs({ {"upper", "Top"}, {"left", "Left"}, {"right", "Right"}, {"lower", "Bottom"} }) do
    local pos, word = item[1], item[2]
    lines[#lines + 1] = ui.row({ gap = 6, align = "center" }, {
      H.label(word, 10, "on_surface_variant", "medium"),
      ui.spacer({ flexGrow = 1 }),
      ui.glyph({ name = "arrow-right", size = 12, color = "on_surface_variant" }),
      H.label(map[pos], 11, if native[pos] == map[pos] then "on_surface" else H.pal.accent, "bold"),
    })
  end
  return ui.row({ align = "center", justify = "center", gap = 34 }, {
    ui.column({ gap = 0, align = "center" }, {
      face("upper"),
      ui.row({ gap = 26 }, { face("left"), face("right") }),
      face("lower"),
    }),
    ui.column({ gap = 4, width = 126 }, lines),
  })
end

function M.new(redraw)
  local view = { visible = false }
  local generation, data, selected, draft, link, note, busy = 0, nil, nil, nil, nil, nil, false
  local function select(key)
    selected, draft, link, note = key, nil, nil, nil
    redraw()
  end
  local function invoke(args, done)
    local localBro = noctalia.fileExists(homeBro)
    -- The mock-only probe creates an explicit local wrapper in the disposable home.
    -- Every other fixture is read-only, even when a system bro happens to be installed.
    if sys.TEST and (not sys.LIVE_BUS() or not localBro) then
      if #args == 0 then
        done({ exitCode = 0, stdout = noctalia.json.encode(sys.fixture().controller or
          { version = 1, controllers = {}, available = false, choices = {} }) })
      else
        done({ exitCode = 1, stdout = "Controller changes are unavailable in this preview." })
      end
      return true
    end
    local argv = { if localBro then homeBro else "bro", "controller", "@panel" }
    for _, arg in ipairs(args) do argv[#argv + 1] = arg end
    if #args > 0 and not sys.TEST then return sys.act(argv, done, nil, 60000) end
    return noctalia.runAsync(argv, done, if #args > 0 then 60000 else 5000)
  end
  local function reload(changed)
    if busy then return end
    local tag = generation
    busy = true
    local function finished(r)
      if tag ~= generation then return end
      busy = false
      local ok, v = pcall(noctalia.json.decode, r.stdout or "")
      if r.exitCode == 0 and ok and type(v) == "table" and v.version == 1
          and type(v.controllers) == "table" and type(v.choices) == "table" then
        data = v
        -- Name the saved layout only after reading the same controller back.
        -- Preserve the helper's separate saved-but-not-applied warning.
        if changed and selected == changed[2] then
          local row = find(data.controllers, selected)
          local current = row and choice(data, row.layout)
          if current then
            note = if changed[1] == "undo" then "Restored " .. current.label .. "."
              else "Applied " .. current.label .. "."
          end
        end
        if selected and selected ~= "all" then
          local row = owner(data.controllers, selected)
          if row then selected = row.key
          else
            selected, draft, link = nil, nil, nil
            note = "This controller isn't connected. Connect it and refresh the list."
          end
        end
      else
        data, note = nil, "Couldn’t read controller settings. Choose Refresh to try again."
      end
      redraw()
    end
    if not invoke({}, finished) then finished({ exitCode = 1 }) end
    redraw()
  end
  local function change(args)
    if busy then return end
    local tag = generation
    busy, note = true, nil
    local function finished(r)
      if tag ~= generation then return end
      busy, draft, link = false, nil, nil
      local reply = noctalia.string.trim(r.stdout or "")
      note = if reply ~= "" then string.match(reply, "^[^\n]+") else "Couldn't save the layout. Refresh to check it."
      if r.exitCode == 0 and args[1] == "link" then selected = args[3] end
      reload(if r.exitCode == 0 and note == "Done." and (args[1] == "undo" or args[1] == "set") then args else nil)
    end
    if not invoke(args, finished) then finished({ exitCode = 1 }) end
    redraw()
  end

  function view.close()
    generation += 1
    view.visible, busy, data, selected, draft, link, note = false, false, nil, nil, nil, nil, nil
  end
  function view.open(address)
    view.close()
    view.visible = true
    selected = if address then "bt:" .. string.lower(address) else nil
    reload()
  end

  local function list(rows)
    if #data.controllers == 0 then
      rows[#rows + 1] = text("No controllers yet. Pair one in Bluetooth or connect it with a USB cable.")
    else
      for _, row in ipairs(data.controllers) do
        local layout = choice(data, row.layout)
        local state = if not row.present then "Saved" elseif not row.reachable then "Unavailable"
          else layout and layout.label or ""
        rows[#rows + 1] = H.listRow("pad " .. row.key, false, {
          ui.glyph({ name = "device-gamepad-2", size = 18, color = H.pal.accent }),
          ui.column({ gap = 2 }, {
            H.label(row.name, 11, "on_surface", "bold", 250),
            H.label((if row.bus == "usb" then "USB" elseif row.bus == "bt" then "Bluetooth" else "Other")
              .. "  ·  " .. string.sub(row.key, -5) .. "  ·  " .. state, 9, "on_surface_variant", "medium", 250),
          }),
          ui.spacer({ flexGrow = 1 }),
          ui.glyph({ name = "chevron-right", size = 13, color = "on_surface_variant" }),
        }, function() select(row.key) end, 44)
      end
    end
    if data.available then
      local c = choice(data, data.all)
      rows[#rows + 1] = H.caption("Default for supported controllers")
      rows[#rows + 1] = H.listRow("pad all", false, {
        ui.glyph({ name = "adjustments", size = 16, color = H.pal.accent }),
        H.label(c and c.label or "Native", 11, "on_surface", "bold", 215),
        ui.spacer({ flexGrow = 1 }),
        ui.glyph({ name = "chevron-right", size = 13, color = "on_surface_variant" }),
      }, function() select("all") end, 32)
      rows[#rows + 1] = text("Each controller keeps its own saved layout.")
    else
      rows[#rows + 1] = text("The controller tools are missing. Choose Report a problem on the Shelf.", H.pal.warn)
    end
  end

  local function details(rows, footer)
    local all = selected == "all"
    local row = find(data.controllers, selected)
    if not row and not all then return end
    local saved = if all then data.all else row.layout
    local layout = choice(data, saved)
    rows[#rows + 1] = text(if all then "Default for supported controllers without their own setting" else row.label,
      "on_surface", 2)
    local canEdit = data.available and (all or row.reachable or (row.saved and not row.present))
    if row and row.reason then rows[#rows + 1] = text(row.reason, H.pal.warn) end
    if layout and canEdit then
      local native = choice(data, "native")
      local pending = choice(data, draft) or layout
      rows[#rows + 1] = H.caption(if draft then "Preview · what the game receives" else "What the game receives")
      rows[#rows + 1] = preview(pending.receives, native.receives)
      for _, c in ipairs(data.choices) do
        local active = c.id == pending.id
        rows[#rows + 1] = H.listRow("layout " .. c.id, active, {
          ui.glyph({ name = if active then "circle-check" else "circle", size = 15,
            color = if active then H.pal.accent else "on_surface_variant" }),
          H.label(c.label, 10.5, "on_surface", "bold", 154),
          ui.spacer({ flexGrow = 1 }),
          H.label(if c.id == "native" then "No swaps" elseif c.id == "swap-ab" then "Bottom ↔ right" else "A ↔ B and X ↔ Y",
            9, "on_surface_variant", "medium", 130),
        }, function()
          draft = if c.id ~= saved then c.id else nil
          link, note = nil, nil
          redraw()
        end, 31)
      end
      rows[#rows + 1] = text("This changes gameplay and menus in every game.")
      if pending.id ~= "native" then rows[#rows + 1] = text(data.steam_note, H.pal.warn) end
      if draft then
        footer[#footer + 1] = H.action("check", "Apply", function()
          if all then change({ "all", draft }) else change({ "set", row.key, draft }) end
        end)
      elseif row and row.previous and row.previous ~= saved then
        local prior = choice(data, row.previous)
        local revert = if prior then "Undo to " .. prior.label else "Undo"
        footer[#footer + 1] = H.action("arrow-back-up", revert, function() change({ "undo", row.key }) end)
      end
    end
    if not row or draft or not data.available then return end
    if link then
      local other = find(data.controllers, link)
      rows[#rows + 1] = text(if other then "Use the same layout as " .. other.label .. "?"
        else "Stop sharing this layout with " .. link .. "?")
      rows[#rows + 1] = ui.row({ key = "link-confirm", gap = 8 }, {
        H.action(if other then "link" else "unlink", if other then "Link" else "Unlink",
          function() change({ if other then "link" else "unlink", row.key, link }) end),
        H.action("x", "Cancel", function() link = nil; redraw() end),
      })
    else
      for _, key in ipairs(row.link_targets or {}) do
        local other = find(data.controllers, key)
        if other then
          rows[#rows + 1] = text("Is this the same pad as " .. other.label .. "?")
          rows[#rows + 1] = ui.row({ gap = 4 }, {
            H.action("link", "Share layout", function() link = key; note = nil; redraw() end),
          })
        end
      end
      for _, key in ipairs(row.aliases or {}) do
        rows[#rows + 1] = text("Linked to " .. key)
        rows[#rows + 1] = ui.row({ gap = 4 }, {
          H.action("unlink", "Separate layouts", function() link = key; note = nil; redraw() end),
        })
      end
    end
  end

  function view.render()
    local rows, footer = {}, {
      H.action("arrow-left", if selected then "Controllers" else "Bluetooth", function()
        if selected then select(nil) else view.close(); redraw() end
      end),
      ui.spacer({ flexGrow = 1 }),
    }
    if busy then
      rows[#rows + 1] = text("Checking controllers…")
    elseif data and selected then
      details(rows, footer)
    elseif data then
      list(rows)
    else
      rows[#rows + 1] = text("Controller settings are unavailable.")
    end
    if not busy and not selected then
      footer[#footer + 1] = H.action("refresh", "Refresh", function() note = nil; reload() end)
    end
    local kids = {
      H.header(if selected then "Button layout" else "Controllers", if draft then "preview" else "", W),
      H.scroll({ key = "controller-" .. (selected or "list"), reveal = link and "link-confirm" or nil },
        { H.card(rows, { gap = 6 }) }),
    }
    if note then kids[#kids + 1] = text(note, "on_surface", 3) end
    kids[#kids + 1] = ui.row({ align = "center", gap = 8 }, footer)
    return H.stage(kids, { gap = 10, width = W, grow = 2 })
  end
  return view
end
return M

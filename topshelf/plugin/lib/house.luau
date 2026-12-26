--!nonstrict
-- HyprBro house style for Top Shelf panels (HOUSE-STYLE.md 8 "not boxy"): chamfered/octagonal tiles, hex chips,
-- neon edge lines with a brighter leading edge on the active tile, smoked-glass depth, scanlines only on emissive
-- bits (lit LEDs), a diamond "gem" slider handle, Peace Out's staggered spring entrance, hover lift and press dip.
--
-- What Noctalia 5.6's plugin drawing API can and can't do (docs/user/plugins/development/declarative-ui.mdx):
--   * ui.box is the only primitive: fill (one flat color), uniform radius, border, borderWidth, softness. No
--     polygons/paths, no per-corner radius, no gradients, no clip paths, no overlay/stack container.
--   * every node takes paint-only translateX/Y, scale, rotation; row/column take `clip` (rectangular).
--   * ui.image draws local PNGs (fit = contain/cover/stretch) but can't be tinted.
-- So a chamfer is built, not drawn: a frame is a 9-slice of plain boxes, and each cut corner is a c x c clipped
-- cell holding ONE square rotated 45 deg and centered on the cell's inner corner - the clip leaves exactly the
-- inner triangle (fill) and the square's border becomes the diagonal neon edge. Live palette colors, anti-aliased,
-- no generated images (so a deck change needs no asset rebuild). Gradients are approximated by stepped bands.
local core = require("./core.luau")
local M = {}

-- Noctalia keeps an omitted flexGrow from whatever node held that tree position before (props like fill/height
-- reset, flexGrow/opacity/visible don't). In panels whose content changes shape (tabs, modes, a new open) a plain
-- row could inherit flexGrow = 1 from an earlier render and inflate its card. Every panel loads this module, so
-- here an omitted flexGrow means 0 for rows, columns and boxes.
do
  local row, col, box = ui.row, ui.column, ui.box
  local function fix(p)
    if type(p) == "table" and p.flexGrow == nil then p.flexGrow = 0 end
    return p
  end
  local ok = pcall(function()
    ui.row = function(p, k) return row(fix(p), k) end
    ui.column = function(p, k) return col(fix(p), k) end
    ui.box = function(p) return box(fix(p)) end
  end)
  if not ok then noctalia.log("topshelf house: could not default flexGrow (ui is read-only)") end
end

M.pal = core.palette()
local pal = M.pal
M.TEST = noctalia.getenv("TOPSHELF_TESTBED") == "1"

local SQ2 = math.sqrt(2)

-- physical pixels per UI unit on the panel's output (UI scale x output scale). Frame metrics snap to whole device
-- pixels: Noctalia places nodes on the pixel grid but keeps fractional sizes, so a 16.2 px slice next to its
-- neighbor leaves a sub-pixel gap that shows as a dark seam under a tinted fill.
local PX = 1
local UI, OUT_H = 1, 720      -- UI scale, the output's logical height
local function measure()
  local ui = tonumber(noctalia.getSetting("accessibility.ui_scale")) or 1
  if ui <= 0 then ui = 1 end
  local name, sc, h = noctalia.focusedOutputName(), 1, nil
  for _, o in ipairs(noctalia.outputs() or {}) do
    if o.name == name and tonumber(o.scale) then sc = tonumber(o.scale); h = tonumber(o.height) end
  end
  PX = ui * sc
  UI = ui
  if h then OUT_H = if h / sc >= 360 then h / sc else h end
end
-- the tallest content (UI units) a panel can show on this output: Noctalia caps a panel at the output height minus
-- the bar and its margins, whatever max_height says (a 720 px logical output at UI 1.2 -> ~518 units)
function M.availH()
  -- bar (<= 48 px), the panel's gap to it and the screen padding (~72 px), Noctalia's panel padding (2 x 14 units)
  -- and the stage's own gaps/marks (~30 units)
  return math.max(260, (OUT_H - 120) / UI - 2 * 14 - 30)
end
-- the content height (units) Noctalia gives a top-anchored attached panel on this output: the output minus the bar and
-- the screen-edge margin (~56 px logical together), minus the panel's own padding (2 x 14). Measured in the bed on
-- 1280 x 720 logical at UI 1.2: 527 units, this gives 525. Customize's scroll edges use it; M.availH stays the
-- conservative figure the notifications panel pages by.
function M.panelH(maxH)
  return math.max(200, math.min(maxH or 1e9, (OUT_H - 56) / UI) - 2 * 14)
end
measure()
local function px(v) if v == nil then return nil end return math.max(1, math.floor(v * PX + 0.5)) / PX end
M.px = px
local EDGE = "outline_variant/0.55"
local FILL = "surface_container/0.28"
local HI = "on_surface/0.06"      -- the smoked glass' top highlight
-- selection/active look: "rainbow" (the deck rainbow along the edges, golden-era's default) or "accent" (one color)
M.RAINBOW = (noctalia.getConfig("accent_style") or "rainbow") == "rainbow"
local LO = "#00000038"            -- and its bottom shade

-- ------------------------------------------------------------------------------------------------- motion
-- Peace Out's entrance (peaceout/src/ui.c appear()): an analytic damped pop, 70 ms lead, 45 ms stagger
local anim = { openedAt = nil, closingAt = nil, closeFn = nil, presses = {}, hovered = {}, render = nil, panel = nil }
local pressQueue = {}   -- test bed: press-all, one control per frame (see M.pressAll)
local MOTION = noctalia.getSetting("shell.animation.enabled") ~= false
local SPEED = math.clamp(tonumber(noctalia.getSetting("shell.animation.speed")) or 1, 0.25, 4)
local function now() return noctalia.nowMs() end
local function appear(k, t)
  local tk = t - (0.07 + 0.045 * k)
  if tk <= 0 then return 0 end
  return 1 - math.exp(-tk / 0.09) * math.cos(tk * 13.0)
end

function M.bind(panelObj, renderFn) anim.panel, anim.render = panelObj, renderFn end

-- ------------------------------------------------------------------------------------------------- containment
-- Noctalia disables an entry after 5 errors (or 3 CPU-budget overruns in a row) within a minute, until the plugin
-- reloads. Every click, hover and frame-tick render built here runs through M.guard: an error is handed to the
-- panel's M.onError (which rebuilds its state and shows a note) instead of reaching Noctalia. pcall also catches
-- the budget interrupt, so the handler can make the next callbacks lighter.
M.onError = nil
-- test bed: every guarded callback's wall time (an upper bound of the CPU time Noctalia budgets), worst per kind
local wall = if type(os) == "table" and os.clock then os.clock else nil
M.timing = {}
function M.guard(where, fn, ...)
  local t0 = if M.TEST and wall then wall() else nil
  local ok, err = pcall(fn, ...)
  if t0 then
    local ms = (wall() - t0) * 1000
    local kind = string.match(tostring(where), "^(%S+)") or "?"
    local e = M.timing[kind] or { n = 0, worst = 0, sum = 0 }
    e.n += 1; e.sum += ms; e.worst = math.max(e.worst, ms)
    M.timing[kind] = e
  end
  if not ok then
    noctalia.log("topshelf caught " .. tostring(where) .. ": " .. tostring(err))
    if M.onError then
      local ok2, err2 = pcall(M.onError, where, err)
      if not ok2 then noctalia.log("topshelf error handler failed: " .. tostring(err2)) end
    end
  end
  return ok
end
function M.guarded(where, fn)
  return function(...) return M.guard(where, fn, ...) end
end
local function kick()
  if anim.panel and MOTION then
    anim.finalFrame = true
    anim.panel.setNeedsFrameTick(true)
  end
end

M.PROBE = false
function M.opened()
  measure()   -- the panel opens on the focused output
  M.handlers, M.hovers = {}, {}   -- test bed: only the controls of the view being shown
  if M.TEST then
    local raw = noctalia.readFile((noctalia.getenv("HOME") or "") .. "/.topshelf-probe")
    M.PROBE = raw ~= nil
  end
  anim.openedAt, anim.closingAt, anim.closeFn = now(), nil, nil
  anim.presses, anim.hovered = {}, {}
  kick()
end

local STAGE_N = 8
local function busy()
  if not MOTION then return false end
  local t = now()
  if anim.closingAt then return true end
  if anim.openedAt and (t - anim.openedAt) * SPEED < 1000 * (0.07 + 0.045 * STAGE_N + 0.6) then return true end
  for _, at in pairs(anim.presses) do if (t - at) * SPEED < 320 then return true end end
  return false
end

-- call from the panel's onFrameTick: re-render while something moves, then stop the frame clock
function M.tick()
  if anim.closingAt and (now() - anim.closingAt) * SPEED >= 150 then
    local fn = anim.closeFn
    anim.closingAt, anim.closeFn = nil, nil
    if fn then M.guard("close", fn) end
    return
  end
  if busy() then
    if anim.render then M.guard("frame", anim.render) end
  elseif anim.panel then
    anim.panel.setNeedsFrameTick(false)
    if anim.finalFrame and anim.render then M.guard("frame", anim.render) end
    anim.finalFrame = false
  end
end

-- play a short exit (lift + fade, 150 ms), then fn (which closes the panel and acts)
function M.closeThen(fn)
  if not MOTION or anim.panel == nil then return fn() end
  anim.closingAt, anim.closeFn = now(), fn
  kick()
end

-- per-block entrance/exit props; k = 0, 1, 2 ... from the top
function M.stageProps(k)
  if not MOTION then return { opacity = 1, translateY = 0, scale = 1 } end
  local t = now()
  if anim.closingAt then
    local p = math.clamp((t - anim.closingAt) * SPEED / 150, 0, 1)
    return { opacity = 1 - p, translateY = -8 * p, scale = 1 - 0.03 * p }
  end
  if anim.openedAt == nil then return { opacity = 1, translateY = 0, scale = 1 } end
  local a = appear(k, (t - anim.openedAt) * SPEED / 1000)
  return { opacity = math.clamp(a * 1.5, 0, 1), translateY = (1 - a) * 14, scale = 0.94 + 0.06 * a }
end

-- wrap a panel's top-level blocks so they enter one after another. opts.grow = the index of the block that takes
-- the height left over (a M.scroll body): the stage then fills the panel, which Noctalia sizes to the content's
-- natural height up to what the output can show, so a page that fits lays out exactly as before and a taller one
-- scrolls inside that block while the blocks around it stay pinned.
function M.stage(kids, opts)
  opts = opts or {}
  local out = {}
  for i, kid in ipairs(kids) do
    local p = M.stageProps(i - 1)
    out[i] = ui.column({ gap = 0, flexGrow = if opts.grow == i then 1 else 0, opacity = p.opacity, translateY = p.translateY,
      scale = p.scale }, { kid })
  end
  if M.PROBE and opts.width then
    -- layout test: magenta marks at the content's left and right bounds (tools/clip-check.py looks for ink beyond)
    local function marks()
      return ui.row({ width = opts.width, height = 2, gap = 0 }, {
        ui.box({ width = 2, height = 2, fill = "#ff00ff" }), ui.spacer({ flexGrow = 1 }), ui.box({ width = 2, height = 2, fill = "#ff00ff" }),
      })
    end
    table.insert(out, 1, marks())
    table.insert(out, marks())
  end
  return ui.column({ gap = opts.gap or 10, width = opts.width, flexGrow = if opts.grow then 1 else 0 }, out)
end

-- ------------------------------------------------------------------------------------------------- scrolling
-- Noctalia's own scroll container (wheel, touchpad, touch drag with fling, its thin thumb, focus moved by Tab is
-- scrolled into view by the host). Give it a key per view (page/section) so a new view starts at the top; `reveal`
-- names a keyed descendant to bring into view (smallest move), `bottomRev` (nil until wanted) jumps to the end,
-- `onScroll` is the name of a global function(offset, maxOffset). Must sit in the stage block named by opts.grow.
function M.scroll(o, kids)
  -- scrollToBottomRev only once a jump was asked for: Noctalia jumps on the first render that carries any value, so
  -- a fresh body (new view, reopened panel) handed a leftover counter would open at the bottom
  return ui.scroll({ key = o.key, flexGrow = 1, gap = o.gap or 10, paddingH = 0, revealKey = o.reveal or "",
    scrollToBottomRev = o.bottomRev, onScroll = o.onScroll }, kids)
end

-- Noctalia treats a 0 width/height as "unset" (the node sizes to its content), so "no layout height" is this
local NIL_H = 0.01

-- two zero-height anchors for the top of a scroll body: revealing one scrolls to the very top; alternate them so
-- a second Home after the user scrolled away still moves (Noctalia re-applies a reveal only when the key changes)
function M.scrollTop()
  return ui.column({ gap = 0, height = NIL_H }, { ui.box({ key = "top-0", height = NIL_H }), ui.box({ key = "top-1", height = NIL_H }) })
end

-- the edges of a scroll body (house hint that there is more): a hairline that lights up in the deck rainbow with a
-- small gem in the middle while content continues past that edge, a faint separator otherwise. The bottom edge also
-- lays a short smoked fade over the last lines of the body (paint-only: a negative translate over the block above
-- it, no layout change, no pointer target), so a cut-off option reads as "continues", not as "clipped".
-- Put both edges in the same column as the M.scroll body (no stage gap between them).
local FADE = { 0.08, 0.18, 0.30, 0.44, 0.58 }
M.EDGE_H = 7
function M.scrollEdge(width, lit, bottom)
  local kids = {}
  if bottom and lit then
    local steps = {}
    for i, a in ipairs(FADE) do steps[i] = ui.box({ height = 4, fill = "surface/" .. tostring(a) }) end
    kids[#kids + 1] = ui.column({ gap = 0, width = width, height = NIL_H, align = "stretch" }, {
      ui.column({ gap = 0, width = width, translateY = -#FADE * 4 }, steps) })
  end
  local line
  if lit then
    local n = #pal.rainbow
    local segs = {}
    for i, c in ipairs(pal.rainbow) do segs[i] = ui.box({ width = width / n, height = 1.5, fill = core.alpha(c, 0.85), softness = 2 }) end
    line = ui.row({ gap = 0, width = width }, segs)
  else
    line = ui.box({ width = width, height = 1, fill = "outline_variant/0.22" })
  end
  kids[#kids + 1] = ui.row({ gap = 0, width = width, height = M.EDGE_H, align = "center" }, { line })
  if lit then
    -- the gem: a 6 px diamond on the line's center, white-hot edge (the LED slider's gem, smaller); paint-only
    kids[#kids + 1] = ui.row({ gap = 0, width = width, height = NIL_H, align = "start" }, {
      ui.box({ width = 6, height = 6, rotation = 45, fill = pal.accent, border = "#ffffffd0", borderWidth = 1, softness = 1.5,
        translateX = width / 2 - 3, translateY = -M.EDGE_H / 2 - 3 }) })
  end
  return ui.column({ gap = 0, width = width }, kids)
end

-- a star badge in the deck rainbow (BrOS's pick): the star glyph drawn once per rainbow band, each band a clipped
-- strip of it, so it reads as one striped neon star (a glyph has a single color; there are no gradients)
function M.star(size, tip)
  local rb = pal.rainbow
  local n = #rb
  local band = size / n
  local rows = {}
  for i, c in ipairs(rb) do
    rows[i] = ui.row({ gap = 0, height = band, width = size, clip = true, align = "start" }, {
      ui.glyph({ name = "star-filled", size = size, color = c, translateY = -(i - 1) * band }),
    })
  end
  return ui.column({ gap = 0, width = size, height = size, tooltip = tip or "BrOS pick" }, rows)
end

local function pressScale(key)
  local at = anim.presses[key]
  if not at or not MOTION then return 1 end
  local t = (now() - at) * SPEED / 1000
  if t > 0.32 then anim.presses[key] = nil; return 1 end
  -- dip to 0.94 and spring back (critically-ish damped)
  return 1 - 0.06 * math.exp(-t / 0.07) * math.cos(t * 9)
end

local function pressing(key)
  local at = anim.presses[key]
  return at ~= nil and (now() - at) * SPEED < 180
end

-- ------------------------------------------------------------------------------------- test-bed press registry
-- the bed has no pointer: `noctalia msg plugin hyprbro/topshelf:<panel> all press "LABEL[=VALUE]"` runs the very
-- closure a click would (registered here by label when the tree is built); sliders take a 0..1 value
M.handlers = {}
M.hovers = {}      -- the headless bed has no pointer device (cursor warps send no enter/leave), so `hover LABEL`
                   -- calls the hover handler directly: it shows the hover style, not pointer delivery
local function reg(label, fn) if M.TEST and label then M.handlers[label] = fn end end
function M.hoverSim(label)
  local fn = M.hovers[label]
  noctalia.log("topshelf hover-sim " .. tostring(label) .. (if fn then "" else " (no such control)"))
  for k, h in pairs(M.hovers) do if k ~= label and anim.hovered[k] then h("false") end end
  if fn then fn("true") end
end
-- press every registered control once (sliders at 50 %), for test/actions-check.sh; actions are dry in the bed
-- one press per frame (each re-renders; thirty in one callback would blow the CPU budget)
function M.pressAll()
  local labels = {}
  for k in pairs(M.handlers) do table.insert(labels, k) end
  table.sort(labels)
  noctalia.log("topshelf press-all " .. #labels .. " controls")
  for _, k in ipairs(labels) do table.insert(pressQueue, { k, M.handlers[k] }) end
  -- drained from a timer chain, not frame ticks: a static panel in the headless bed gets no frame callbacks, so a
  -- frame-driven queue stalled until the next redraw (and ran into the next open)
  local function step()
    if M.pressNext() then noctalia.runAsync({ "sleep", "0.03" }, step) end
  end
  step()
end
function M.pressNext()
  local job = table.remove(pressQueue, 1)
  if job == nil then return false end
  local ok, err = pcall(job[2], 0.5)
  if not ok then noctalia.log("topshelf press-all " .. job[1] .. " failed: " .. tostring(err)) end
  return true
end

function M.press(payload)
  local label, val = string.match(payload or "", "^(.-)=(.*)$")
  label = label or payload
  local fn = M.handlers[label]
  noctalia.log("topshelf press " .. tostring(label) .. (if fn then "" else " (no such control)"))
  if fn then fn(tonumber(val)) end
end

-- subtree memoization support (Customize caches option rows: Noctalia gives a callback 25 ms of CPU and a big page
-- rebuilt every frame of the entrance came close). While a collector is open, every interactive key built is
-- recorded, so the cache can tell whether that subtree's hover/press look changed.
local collector = nil
function M.collectBegin() collector = {} end
function M.collectEnd() local c = collector; collector = nil; return c or {} end
-- the hover/press state of those keys as a string; nil while one of them is mid-press (its dip animates every frame)
function M.keysSig(keys)
  local parts = {}
  local t = now()
  for _, k in ipairs(keys) do
    local at = anim.presses[k]
    if at and (t - at) * SPEED < 340 then return nil end
    if anim.hovered[k] then parts[#parts + 1] = k end
  end
  return table.concat(parts, "\1")
end

-- interactive wrapper: hover/press bookkeeping + the click itself
local function interact(key, onClick)
  if collector then collector[#collector + 1] = key end
  local function click(v)
    anim.presses[key] = now()
    kick()
    if onClick then M.guard("click " .. tostring(key), onClick, v) end
  end
  reg(key, click)
  local function hover(state)
    local on = state == "true"
    if (anim.hovered[key] == true) ~= on then
      anim.hovered[key] = on or nil
      if anim.render then M.guard("hover", anim.render) end
    end
  end
  if M.TEST then M.hovers[key] = hover end
  return click, hover
end

-- ------------------------------------------------------------------------------------------- geometry
-- a cut corner: a c x c clipped cell holding one c x c square, painted rotated 45 deg and scaled by sqrt 2
-- (paint-only, so layout never sees an oversized child) and moved onto the cell's inner corner: the clip keeps exactly
-- the inner triangle (fill) and the square's border becomes the diagonal edge
local function cutCorner(c, which, fill, edge, ew, glow, img)
  if img then
    -- experiment (round 4, test bed only): a pre-rendered corner image, 1:1 device pixels
    return ui.row({ width = c, height = c, gap = 0 }, { ui.image({ path = img, width = c, height = c, fit = "stretch" }) })
  end
  local ix = if which == "tl" or which == "bl" then c else 0
  local iy = if which == "tl" or which == "tr" then c else 0
  -- (round 4: a 1-device-px seam remains where the hard-edged clip meets the neighbor's anti-aliased edge at a
  -- fractional position; insetting the clip makes a dark gap instead; pre-rendered corner images show the same seam
  -- and a softer diagonal - measured in the bed, REPORT round 4)
  return ui.row({ width = c, height = c, clip = true, gap = 0 }, {
    ui.box({ width = c, height = c, rotation = 45, scale = SQ2, fill = fill, border = edge, borderWidth = ew / SQ2,
      softness = glow, translateX = ix - c / 2, translateY = iy - c / 2 }),
  })
end

-- a square corner of the same frame: two edge strokes meeting, over the fill
local function squareCorner(c, which, fill, edgeH, edgeV, ew)
  local top = which == "tl" or which == "tr"
  local left = which == "tl" or which == "bl"
  local v = ui.row({ gap = 0, flexGrow = 1, align = "stretch", justify = if left then "start" else "end" },
    { ui.box({ width = ew, fill = edgeV }) })
  local h = ui.box({ height = ew, fill = edgeH })
  return ui.column({ width = c, height = c, gap = 0, fill = fill, align = "stretch" }, if top then { h, v } else { v, h })
end

-- Older shells keep the existing faceted frame and hit regions.
function M.pill(o, kids)
  if not ui.glassRow or not noctalia.getConfig("glass_pills") then return M.frame(o, kids) end
  return ui.glassRow({ width = o.w, height = o.h, radius = o.h / 2, gap = o.gap or 0,
    paddingH = (o.padH or 0) + o.cut, align = o.align, justify = o.justify,
    fill = core.glassFill(), border = o.tint, borderWidth = 1 }, kids)
end

-- frame(o, kids): the house shape around a column (or row, o.row = true) of kids.
--   o.cut (px), o.cuts = { tl, tr, bl, br } (default all four: an octagon), o.fill, o.hi (top highlight line),
--   o.edge, o.lead (top + left + top-left cut, the "leading edge"), o.leadFade (the top edge fades from lead to
--   edge), o.ew (edge width), o.glow (softness of the lead), o.w / o.h, o.padH / o.padV, o.gap / o.align /
--   o.justify, o.onClick, o.onHover, o.tooltip, o.opacity / o.translateY / o.scale
-- Layout is column-major so the body is ONE fill rect (a container's fill paints behind its own children - the only
-- overlay the API has): [left: corner, edge strip, corner] [center: the fill, with the top edge, highlight, content,
-- shade and bottom edge painted over it] [right: corner, edge strip, corner]. Remaining seams are the two vertical
-- column joins and four c-wide corner joins (sub-pixel anti-aliasing, ~1 % luminance).
function M.frame(o, kids)
  local c, ew = px(o.cut or 8), px(o.ew or 1)
  o.w, o.h = px(o.w), px(o.h)
  local fill, edge = o.fill or FILL, o.edge or EDGE
  local lead = o.lead or edge
  local rb = pal.rainbow
  local rightEdge, bottomEdge, cornerEdge = edge, nil, {}
  if o.rainbow then
    -- the deck rainbow runs along the top (bright, glowing) and the bottom (dim); the sides take its end colors
    lead = rb[1]
    rightEdge = core.alpha(rb[#rb], 0.6)
    cornerEdge = { tr = core.alpha(rb[#rb], 0.75), bl = core.alpha(rb[1], 0.45), br = core.alpha(rb[#rb], 0.45) }
    o.glow = o.glow or 2.5
  end
  local cuts = o.cuts or { tl = true, tr = true, bl = true, br = true }
  local glow = o.glow or 1
  local leadSoft = if lead ~= edge then glow else 1
  local function corner(which)
    local isLead = which == "tl"
    if cuts[which] then return cutCorner(c, which, fill, if isLead then lead else (cornerEdge[which] or edge), ew, if isLead then leadSoft else 1,
      o.cornerImages and o.cornerImages[which]) end
    -- the top edge and the left strip are the lead; a square corner continues whichever strokes meet it
    return squareCorner(c, which, fill, if isLead then lead else edge, if isLead or which == "bl" then lead else edge, ew)
  end
  local function side(left)
    -- explicit sizes where known: flex-distributed sizes leave sub-pixel gaps (visible seams) at fractional scales.
    -- flexGrow is always set (0, never nil): Noctalia keeps an omitted flexGrow from the node's previous render, so a
    -- reused node would keep growing (cards rendered twice as tall after a fixture/state change)
    -- A stretched box retains its last arranged height when omitted. Start each measure
    -- at zero so the vertical edge can shrink with a shorter card.
    local strip = ui.row({ gap = 0, flexGrow = if o.h then 0 else 1, height = if o.h then o.h - 2 * c else nil, fill = fill,
      align = "stretch", justify = if left then "start" else "end" },
      { ui.box({ width = ew, height = 0, fill = if left then lead else rightEdge, softness = if left then leadSoft else 1 }) })
    return ui.column({ width = c, gap = 0, align = "stretch" },
      { corner(if left then "tl" else "tr"), strip, corner(if left then "bl" else "br") })
  end
  local function rainbowRow(alpha, soft)
    local segs = {}
    for i, col in ipairs(rb) do segs[i] = ui.box({ flexGrow = 1, height = ew, fill = core.alpha(col, alpha), softness = soft }) end
    return ui.row({ gap = 0, height = ew }, segs)
  end
  local topEdge
  if o.rainbow then
    topEdge = rainbowRow(1, glow)
    bottomEdge = rainbowRow(0.45, 1)
  elseif o.leadFade then
    topEdge = ui.row({ gap = 0, height = ew }, {
      ui.box({ flexGrow = 2, height = ew, fill = lead, softness = glow }),
      ui.box({ flexGrow = 2, height = ew, fill = core.alpha(o.leadFade, 0.7) }),
      ui.box({ flexGrow = 3, height = ew, fill = edge }),
    })
  else
    topEdge = ui.box({ height = ew, fill = lead, softness = leadSoft })
  end
  local content = (if o.row then ui.row else ui.column)({
    gap = o.gap or 4, flexGrow = 1, paddingH = o.padH or 0, paddingV = o.padV or 0,
    align = o.align or (if o.row then "center" else "stretch"), justify = o.justify or "center",
  }, kids)
  local pad = math.max(0, c - ew - 1)
  -- an explicit height with a fixed-size frame: a reused node could keep a stale cross size (the selected rail tab's
  -- center stopped half way, its bottom edge under the label)
  local center = ui.column({ gap = 0, flexGrow = if o.w then 0 else 1, width = if o.w then o.w - 2 * c else nil,
    height = o.h, fill = fill, align = "stretch" }, {
    topEdge, ui.box({ height = 1, fill = o.hi or HI }),
    -- A rainbow adds two rows. Keep the growing body distinct from those fixed edges
    -- when the shell reconciles children by type and key on a selection change.
    ui.row({ key = "frame-body", gap = 0, flexGrow = 1, paddingV = pad, align = "stretch" }, { content }),
    ui.box({ height = 1, fill = LO }), bottomEdge or ui.box({ height = ew, fill = edge }),
  })
  return ui.row({ key = o.key, gap = 0, width = o.w, height = o.h, align = "stretch", onClick = o.onClick, onMiddleClick = o.onMiddleClick, onHover = o.onHover,
    focusRing = if M.focusRings and o.onClick then true else nil,
    tooltip = o.tooltip, opacity = o.opacity or 1, translateY = o.translateY or 0, scale = o.scale or 1 },
    { side(true), center, side(false) })
end

-- ------------------------------------------------------------------------------------------- pieces
function M.rainbowLine(width, alpha)
  local n = #pal.rainbow
  local kids = {}
  for i, c in ipairs(pal.rainbow) do
    kids[i] = ui.box({ width = width / n, height = 1.5, fill = core.alpha(c, alpha or 0.9), softness = 1 })
  end
  return ui.row({ gap = 0, width = width }, kids)
end

-- header: a cut tab (accent, chamfered on the right) + title, the deck rainbow underneath
function M.header(title, sub, width, action)
  return ui.column({ gap = 6 }, {
    ui.row({ gap = 8, align = "center" }, {
      M.frame({ cut = 5, cuts = { tr = true, bl = true }, ew = 1, fill = core.alpha(pal.accent, 0.16),
        edge = core.alpha(pal.accent, 0.7), lead = pal.accent, glow = 2, padH = 4, row = true }, {
        ui.label({ text = string.upper(title), fontSize = 10.5, fontWeight = "heavy", color = pal.accent }),
      }),
      ui.spacer({ flexGrow = 1 }),
      action or ui.label({ text = sub or "", fontSize = 10, fontWeight = "medium", color = "on_surface_variant", maxLines = 1,
        maxWidth = (width or 360) - 150 }),
    }),
    M.rainbowLine(width or 360, 0.8),
  })
end

-- card: smoked-glass plate, top-left and bottom-right cut
function M.card(kids, opts)
  opts = opts or {}
  return M.frame({ key = opts.key, cut = 10, cuts = { tl = true, br = true }, ew = 1, fill = opts.fill or "surface_container/0.22",
    edge = opts.border or core.alpha(pal.accent, 0.22), lead = core.alpha(pal.accent, 0.5),
    padH = opts.padding or 2, padV = 0, gap = opts.gap or 8 }, kids)
end

function M.label(text, size, color, weight, maxW)
  return ui.label({ text = text or "", fontSize = size or 11, color = color or "on_surface", fontWeight = weight or "medium",
    maxLines = 1, maxWidth = maxW })
end

function M.caption(text, maxW)
  return ui.label({ text = string.upper(text or ""), fontSize = 8.5, fontWeight = "bold", color = "on_surface_variant",
    maxLines = 1, maxWidth = maxW })
end

-- an emissive LED: lit = horizontal scanlines (strips of full color over a dimmer base), unlit = flat and dim
local function led(w, h, color, lit, muted)
  if lit and not muted then
    local strips, n = {}, math.max(2, math.floor((h + 1) / 3))
    for i = 1, n do strips[i] = ui.box({ flexGrow = 1, fill = color, softness = 1.2 }) end
    return ui.column({ width = w, height = h, gap = 1, fill = core.alpha(color, 0.55), radius = 1,
      align = "stretch" }, strips)
  end
  return ui.box({ width = w, height = h, radius = 1,
    fill = if muted then core.alpha(color, if lit then 0.30 else 0.10) else core.alpha(color, 0.13) })
end

-- clickable LED slider: n segments, click segment i -> onSet(i / n); a diamond "gem" rides the lit end
-- opts.label registers it for the test bed (`press "volume=0.4"`)
function M.ledSlider(value, n, onSet, opts)
  opts = opts or {}
  local cols = core.segmentColors(pal, n, opts.mode or "deck")
  local lit = math.clamp(math.round((value or 0) * n), 0, n)
  local w, h, gap = opts.w or 9, opts.h or 14, opts.gap or 2
  reg(opts.label, function(v) if v then onSet(math.clamp(v, 0, 1)) end end)
  local kids = {}
  for i = 1, n do
    -- the segment's click target runs to the next one: a click between two LEDs counts too
    kids[i] = ui.row({ width = w + gap, height = h, onClick = function() onSet(i / n) end,
      tooltip = string.format("%d%%", math.round(100 * i / n)) }, { led(w, h, cols[i], i <= lit, opts.muted) })
  end
  if lit > 0 and not opts.muted then
    -- the gem: a 9 px square at 45 deg, painted over the boundary of the last lit LED (paint-only offset, so the
    -- slider's layout and hit targets don't move)
    local g = 9
    local x = lit * (w + gap) - gap / 2 - g / 2           -- gem center over the lit end
    local laidOut = n * (w + gap)                          -- where layout put it (after the last LED)
    kids[n + 1] = ui.box({ width = g, height = g, rotation = 45, fill = cols[lit], border = "#ffffffd0", borderWidth = 1.2,
      softness = 1.5, translateX = x - laidOut })
  end
  return ui.row({ gap = 0, align = "center" }, kids)
end

function M.signal(level)          -- 0..4 Wi-Fi bars, emissive when lit
  local kids = {}
  for i = 1, 4 do
    kids[i] = led(3, 3 + 3 * i, pal.accent, i <= level, false)
  end
  return ui.row({ gap = 1.5, align = "end", height = 15 }, kids)
end

-- quick toggle tile: an octagon; active = accent glass, bright leading edge fading along the top
function M.tile(glyph, label, sub, on, onClick, width, id)
  local key = id or label
  local click, hover = interact(key, onClick)
  local hov, sc = anim.hovered[key], pressScale(key)
  local flash = pressing(key)
  local W = width or 104
  local rainbow = on and M.RAINBOW and not flash
  return M.frame({
    -- a fresh node per look: the rainbow edges are rows where the plain edges are boxes, and a node reused across
    -- that change kept its old layout (the bottom rainbow was drawn through the "on" label after a click)
    key = key .. (if on then ":on" else ":off") .. (if rainbow then ":rb" else ""),
    w = W, h = 58, cut = 9, ew = if on then 1.5 else 1, padH = 2, gap = 3,
    fill = if on and M.RAINBOW then (if hov then "surface_container/0.55" else "surface_container/0.45")
      elseif on then core.alpha(pal.accent, if hov then 0.26 else 0.19) elseif hov then "surface_container/0.40" else FILL,
    edge = if on then core.alpha(pal.accent, 0.45) elseif hov then "outline/0.8" else EDGE,
    lead = if flash then "#ffffff" elseif on then pal.accent elseif hov then core.alpha(pal.accent, 0.7) else EDGE,
    leadFade = if on then pal.accent else nil, glow = if on then 2.5 else 1, rainbow = rainbow,
    onClick = click, onHover = hover, translateY = if hov then -1 else 0, scale = sc,
  }, {
    ui.row({ gap = 6, align = "center" }, {
      ui.glyph({ name = glyph, size = 15, color = if on then pal.accent else "on_surface_variant" }),
      M.label(label, 10.5, if on then "on_surface" else "on_surface_variant", "bold", W - 44),
    }),
    M.label(sub or (if on then "on" else "off"), 9, "on_surface_variant", "medium", W - 22),
  })
end

-- action chip: a hex (top-left + bottom-right cut, the house "tab")
function M.action(glyph, label, onClick, accent, maxW, id)
  local c = accent or pal.accent
  local key = id or label
  local click, hover = interact(key, onClick)
  local hov, flash = anim.hovered[key], pressing(key)
  return M.frame({
    h = 28, cut = 7, cuts = { tl = true, br = true }, ew = 1, padH = 4, row = true, gap = 6,
    fill = core.alpha(c, if hov then 0.22 else 0.11), edge = core.alpha(c, if hov then 0.75 else 0.45),
    lead = if flash then "#ffffff" else core.alpha(c, if hov then 1 else 0.8), glow = if hov then 2.5 else 1.5,
    onClick = click, onHover = hover, scale = pressScale(key), translateY = if hov then -1 else 0,
  }, {
    ui.glyph({ name = glyph, size = 13, color = c }),
    M.label(label, 10, "on_surface", "bold", maxW or 200),
  })
end

-- icon button: a small octagon
function M.iconButton(glyph, onClick, on, tip, id)
  local key = id or tip or glyph
  local click, hover = interact(key, onClick)
  local hov, flash = anim.hovered[key], pressing(key)
  return M.frame({
    w = 30, h = 30, cut = 7, ew = 1, row = true, justify = "center", align = "center", gap = 0, tooltip = tip,
    fill = if on then core.alpha(pal.accent, 0.22) elseif hov then "surface_container/0.40" else FILL,
    edge = if on then core.alpha(pal.accent, 0.6) else EDGE,
    lead = if flash then "#ffffff" elseif on or hov then pal.accent else EDGE, glow = if on then 2 else 1,
    rainbow = on and M.RAINBOW and not flash,
    onClick = click, onHover = hover, scale = pressScale(key), translateY = if hov then -1 else 0,
  }, { ui.glyph({ name = glyph, size = 14, color = if on or hov then pal.accent else "on_surface_variant" }) })
end

-- a list row (devices, networks): selected = a hex tab with the bright leading edge, hover = a faint frame
function M.listRow(key, on, kids, onClick, h, accent)
  local color = accent or pal.accent
  local rainbow = M.RAINBOW and accent == nil
  local click, hover = interact(key, onClick)
  local hov, flash = anim.hovered[key], pressing(key)
  local clear = "#00000000"
  return M.frame({ key = "row:" .. key,
    h = h or 28, cut = 6, cuts = { tl = true, br = true }, ew = 1, padH = 2, row = true, gap = 8, justify = "start",
    fill = if on and rainbow then "surface_container/0.42" elseif on then core.alpha(color, 0.13)
      elseif hov then "surface_container/0.35" else clear,
    edge = if on then core.alpha(color, 0.35) elseif hov then "outline_variant/0.6" else clear,
    lead = if flash then "#ffffff" elseif on then color elseif hov then "outline_variant/0.9" else clear,
    rainbow = on and rainbow and not flash, glow = if on then 3 else 1,     -- the selection's gentle neon glow
    onClick = click, onHover = hover, scale = pressScale(key),
  }, kids)
end

-- a click target for any node (registered by key for the test bed's press IPC, gets the press dip bookkeeping)
function M.target(key, onClick) return (interact(key, onClick)) end

M.hovered = function(key) return anim.hovered[key] == true end

return M

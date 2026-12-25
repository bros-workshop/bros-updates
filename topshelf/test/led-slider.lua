-- The bar's LED sliders (volume, microphone, seek): every pixel along them is a click target, with no dead gaps.
local file = assert(io.open("topshelf/plugin/lib/house.luau"))
local source = file:read("*a")
file:close()
local body = assert(source:match("(function M%.ledSlider.-\nend\n)"))
local function node(kind) return function(props, kids) return { kind = kind, props = props, kids = kids } end end
local env = setmetatable({ M = {}, pal = {}, reg = function() end, led = function() return {} end,
  core = { segmentColors = function() return {} end }, ui = { row = node("row"), box = node("box") },
  math = setmetatable({ round = function(x) return math.floor(x + 0.5) end,
    clamp = function(x, lo, hi) return math.max(lo, math.min(hi, x)) end }, { __index = math }) }, { __index = _G })
assert(load(body, "ledSlider", "t", env))()

local got
local slider = env.M.ledSlider(0.5, 20, function(v) got = v end, { w = 8, gap = 2 })
local width = 0
for i = 1, 20 do
  local target = slider.kids[i].props
  target.onClick()
  assert(math.abs(got - i / 20) < 1e-9)
  width = width + target.width
end
assert((slider.props.gap or 0) == 0 and width == 20 * (8 + 2), "clicks between two segments must count")

-- BrOS: a plugged-in microphone is the one every app hears, and the person's own choice wins.
--
-- "order" is the whole policy: every microphone somebody chose or plugged in, most wanted first. The first one that is
-- there is the default. If none is, WirePlumber picks, but never a Bluetooth headset (listening squeezes its music) or a
-- dock while something else can hear.
--
-- A headset jack needs more. Some cards put its microphone on a node of its own, others make it one more port of the
-- built-in one; "#jack" marks it in the order either way it is shared. And many jacks feel the headphones but not the
-- microphone: those ask once, through a file that starts mixer/mic_question.py. The answer is kept for that card.
--
-- Metadata "bros.mics" tells the rest of BrOS what this knows. "bros.mic" is how it is told something:
--   { "use": KEY }, { "card": NAME, "answer": "headset" | "headphones" }

cutils = require ("common-utils")
devinfo = require ("device-info-cache")
log = Log.open_topic ("s-bros-mics")

SETTLE = 2500   -- ms: a plug going in touches several contacts
state = State ("bros-mics")
question = State ("bros-mic-question")
kept = state:load ()
order = kept.order and Json.Raw (kept.order):parse () or {}
present, jacks = {}, {}   -- what the last look found
asked, ports, turned = {}, {}, {}   -- by card: a question on its way, the port in use, the port asked for here
current, written, published = nil, nil, nil

-- The first start ever begins with the choices WirePlumber remembers. What is plugged in already goes below them.
arriving = not kept.order
if arriving then
  local stock, key, n = State ("default-nodes"):load (), "default.configured.audio.source", 0
  while stock [key] do
    table.insert (order, stock [key])
    key, n = "default.configured.audio.source." .. n, n + 1
  end
  Core.timeout_add (5000, function () arriving = false return false end)
end

function save ()
  kept.order = Json.Array (order):to_string ()
  state:save_after_timeout (kept)
end

function objects (kind)
  return cutils.get_object_manager (kind)
end

function place (key)
  for i, k in ipairs (order) do
    if k == key then return i end
  end
end

-- Above everything that is there now, below what isn't: a headset in a drawer keeps its place.
function choose (key)
  local at = place (key)
  if at then table.remove (order, at) end
  local top
  for i, k in ipairs (order) do
    if present [k] then top = i break end
  end
  table.insert (order, top or at or #order + 1, key)
  save ()
end

-- ---------------------------------------------------------------- jacks

function routes (device, id)
  local list = {}
  for p in device:iterate_params (id) do
    local route = cutils.parseParam (p, id)
    if route then table.insert (list, route) end
  end
  return list
end

function has (text, ...)
  for _, word in ipairs { ... } do
    if text:find (word, 1, true) then return true end
  end
  return false
end

function named (route)
  return (route.name .. " " .. (route.description or "")):lower ()
end

-- How likely an input is the microphone of what goes in the headphone jack. 0: it isn't.
function jackness (route)
  local text = named (route)
  if route.direction ~= "Input" or has (text, "internal", "digital", "rear", "dock") then return 0 end
  if has (text, "headset") then return 4 end
  if not has (text, "mic") then return 0 end
  if has (text, "headphone") then return 3 end
  if has (text, "front") then return 2 end
  return route.available ~= "unknown" and 1 or 0
end

function look_at_card (device)
  local props = device.properties
  if props ["device.api"] ~= "alsa" or props ["device.bus"] == "usb" then return end
  local mic, best, phones = nil, 0, nil
  local all = routes (device, "EnumRoute")
  for _, route in ipairs (all) do
    local rank = jackness (route)
    if rank > best then mic, best = route, rank end
    if route.direction == "Output" and has (named (route), "headphone", "headset") and phones ~= "yes" then
      phones = route.available
    end
  end
  if not mic then return end

  local jack = { device = device, card = props ["device.name"], route = mic, phones = phones,
                 heard = mic.available == "yes", answer = kept ["answer." .. props ["device.name"]] }
  for node in objects ("node"):iterate { Constraint { "media.class", "=", "Audio/Source" },
                                         Constraint { "device.id", "=", tostring (device ["bound-id"]) } } do
    local id = tonumber (node.properties ["card.profile.device"])
    if id and cutils.arrayContains (mic.devices or {}, id) then
      jack.node, jack.id = node.properties ["node.name"], id
    end
  end
  if not jack.node then return end
  for _, route in ipairs (all) do
    if route.direction == "Input" and route.index ~= mic.index and cutils.arrayContains (route.devices or {}, jack.id) then
      jack.shared = true
      if route.available ~= "no" and (not jack.other or route.priority > jack.other.priority) then
        jack.other = route
      end
    end
  end
  jack.key = jack.shared and jack.node .. "#jack" or jack.node
  -- One plug carries both: with no headphones there, a "yes" from the microphone contact is a mistake.
  local empty = phones == "no" and best > 2
  jack.there = not empty and (jack.heard or (jack.answer == "headset" and phones ~= "no"))
  jack.ask = phones == "yes" and not jack.heard and not jack.answer
  return jack
end

-- ---------------------------------------------------------------- one look at every microphone

function look (stock)
  local found, plugged = {}, {}
  jacks = {}
  for device in objects ("device"):iterate () do
    local jack = look_at_card (device)
    if jack then
      table.insert (jacks, jack)
      if jack.there then
        found [jack.key] = jack
        table.insert (plugged, { key = jack.key, jack = true })
      end
    end
  end
  for name, node in pairs (stock) do
    if not found [name] then found [name] = node end
    local id = node.properties ["device.id"]
    local device = id and objects ("device"):lookup { Constraint { "bound-id", "=", id, type = "gobject" } }
    local about = device and device.properties or {}
    local text = ""
    for _, key in ipairs { "device.product.name", "device.description", "device.nick", "device.form-factor" } do
      text = text .. " " .. (about [key] or ""):lower ()
    end
    if node.properties ["media.class"] == "Audio/Sink" then
      node.shy = "monitor"
    elseif about ["device.api"] == "bluez5" then
      node.shy = "bluetooth"
      node.headset = has (text, "headset", "headphone", "hands-free", "earbuds")
    elseif about ["device.vendor.id"] == "0x17e9" or has (text, "dock", "display", "hdmi", "capture") then
      node.shy = "dock"
    elseif about ["device.bus"] == "usb" and not has (text, "webcam", "camera") then
      table.insert (plugged, { key = name })
    end
  end
  for _, jack in ipairs (jacks) do
    if jack.shared then
      found [jack.node] = (jack.other or not jack.there) and stock [jack.node] or jack.other
    elseif not jack.there and found [jack.node] then   -- it can't tell, and nobody has said: better than nothing at all
      found [jack.node] = jack.answer ~= "headphones" and { shy = "jack" } or nil
    end
  end

  present = found
  for _, new in ipairs (plugged) do
    if not place (new.key) then
      if arriving and not new.jack then
        table.insert (order, new.key)
        save ()
      else
        choose (new.key)
      end
    end
  end
end

-- ---------------------------------------------------------------- telling and asking

function default_metadata ()
  return cutils.get_default_metadata_object ()
end

function publish ()
  local list = {}
  for _, jack in ipairs (jacks) do
    table.insert (list, Json.Object {
      card = jack.card, key = jack.key, node = jack.node, shared = jack.shared or false,
      name = jack.route.description or "", other = jack.other and jack.other.description or "",
      plugged = jack.there or (jack.phones ~= "no" and jack.phones ~= nil), there = jack.there,
      turned = wants_jack (jack), ask = jack.ask, answer = jack.answer or "",
    })
  end
  local text = Json.Object { using = current or "", jacks = Json.Array (list) }:to_string ()
  local metadata = default_metadata ()
  if metadata and text ~= published then
    published = text
    metadata:set (0, "bros.mics", "Spa:String:JSON", text)
  end
end

function put_question (about, value)
  question:save { [about] = value }
end

function ask ()
  for _, jack in ipairs (jacks) do
    if not jack.ask then
      if jack.phones ~= "yes" then asked [jack.card] = nil end
    elseif not asked [jack.card] then
      asked [jack.card] = true
      Core.timeout_add (SETTLE, function ()
        for _, now in ipairs (jacks) do
          if now.card == jack.card and now.ask then put_question ("jack", now.card) end
        end
        return false
      end)
    end
  end
  for name, node in pairs (present) do
    if node.shy == "bluetooth" and node.headset and name ~= current and not place (name) and not kept ["offered." .. name] then
      kept ["offered." .. name] = "yes"
      state:save_after_timeout (kept)
      put_question ("bluetooth", name)
    end
  end
end

-- ---------------------------------------------------------------- choosing the default

SimpleEventHook {
  name = "bros/find-microphone",
  before = { "default-nodes/find-selected-default-node", "default-nodes/find-stored-default-node",
             "default-nodes/find-best-default-node" },
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "select-default-node" },
      Constraint { "default-node.type", "=", "audio.source" },
    },
  },
  execute = function (event)
    local available = event:get_data ("available-nodes")
    local stock, keep = {}, {}
    for _, props in ipairs (available and available:parse () or {}) do
      stock [props ["node.name"]] = { properties = props }
    end
    look (stock)
    if port_chosen () then look (stock) end

    current = nil
    for _, key in ipairs (order) do
      if present [key] then current = key break end
    end
    local name = current and current:gsub ("#jack$", "") or nil

    local plain = false
    for key, node in pairs (present) do
      plain = plain or not node.shy
    end
    for node in objects ("node"):iterate { Constraint { "media.class", "matches", "Audio/*" } } do
      local props = node.properties
      local found = present [props ["node.name"]]
      if stock [props ["node.name"]] and found and not (plain and found.shy) then
        table.insert (keep, Json.Object (props))
      end
    end
    event:set_data ("available-nodes", Json.Array (keep))
    if name then
      event:set_data ("selected-node", name)
      event:set_data ("selected-node-priority", 40000)
    end

    -- Other programs show and change the configured one, so it always says what is in use.
    local metadata = default_metadata ()
    local value = metadata and metadata:find (0, "default.configured.audio.source")
    local configured = value and Json.Raw (value):parse ().name
    if metadata and configured ~= name then
      written = name
      metadata:set (0, "default.configured.audio.source", name and "Spa:String:JSON" or nil,
                    name and Json.Object { ["name"] = name }:to_string () or nil)
    end
    turn_ports ()
    publish ()
    ask ()
  end
}:register ()

-- ---------------------------------------------------------------- the port, where the jack shares the built-in's node

function wants_jack (jack)
  if not jack.there then return false end
  local mine, plain = place (jack.key), place (jack.node)
  return mine ~= nil and (plain == nil or mine < plain)
end

-- The port this card should move to, or nil to leave WirePlumber's own pick (line in, a rear jack) alone.
function better_port (jack, index)
  local want = wants_jack (jack) and jack.route or (index == jack.route.index and jack.other) or nil
  if want and want.index ~= index then
    turned [jack.card] = want.index
    return Json.Object { index = want.index }:to_string ()
  end
end

function active_port (jack)
  for _, route in ipairs (routes (jack.device, "Route")) do
    if route.device == jack.id then return route end
  end
end

-- Another program's port list is a way to choose, too: a change that wasn't asked for here.
function port_chosen ()
  local chosen = false
  for _, jack in ipairs (jacks) do
    local port = jack.shared and active_port (jack)
    if port then
      local before = ports [jack.card]
      if before and before ~= port.index and turned [jack.card] and turned [jack.card] ~= port.index then
        chosen = use (port.index == jack.route.index and jack.key or jack.node) or chosen
      end
      ports [jack.card] = port.index
    end
  end
  return chosen
end

function turn_ports ()
  for _, jack in ipairs (jacks) do
    local port = jack.shared and active_port (jack)
    local want = port and better_port (jack, port.index)
    if want then
      local event = cutils.source_plugin:call ("create-event", "select-routes", jack.device, nil)
      event:set_data ("selected-routes", Properties { [tostring (jack.id)] = want })
      EventDispatcher.push_event (event)
    end
  end
end

-- A profile change or a plug makes WirePlumber choose ports again.
SimpleEventHook {
  name = "bros/find-microphone-port",
  after = { "device/find-stored-routes", "device/find-best-routes" },
  before = { "device/apply-route-props", "device/apply-routes" },
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "select-routes" },
      Constraint { "profile.active-device-ids", "is-present" },
    },
  },
  execute = function (event)
    local jack = look_at_card (event:get_subject ())
    local routes = event:get_data ("selected-routes")
    local chosen = jack and jack.shared and routes and routes [tostring (jack.id)]
    if not chosen then return end
    if jack.there and not place (jack.key) then choose (jack.key) end
    turned [jack.card] = Json.Raw (chosen):parse ().index
    local want = better_port (jack, turned [jack.card])
    if want then
      routes [tostring (jack.id)] = want
      event:set_data ("selected-routes", routes)
    end
  end
}:register ()

-- ---------------------------------------------------------------- being told

function answer (jack, word)
  kept ["answer." .. jack.card] = word
  save ()
end

-- Choosing a jack's microphone while something is in the jack also says that it has one.
function use (key)
  for _, jack in ipairs (jacks) do
    if jack.key == key and not jack.there and jack.phones ~= "no" then answer (jack, "headset") end
  end
  if key == current then return false end
  choose (key)
  return true
end

SimpleEventHook {
  name = "bros/microphone-chosen",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "metadata-changed" },
      Constraint { "metadata.name", "=", "default" },
      Constraint { "event.subject.key", "c", "default.configured.audio.source", "bros.mic" },
    },
  },
  execute = function (event)
    local props = event:get_properties ()
    local value = props ["event.subject.value"]
    if not value then return end
    local said = Json.Raw (value):parse ()
    if props ["event.subject.key"] == "bros.mic" then
      for _, jack in ipairs (jacks) do
        if jack.card == said.card and (said.answer == "headset" or said.answer == "headphones") then
          answer (jack, said.answer)
          if said.answer == "headset" then choose (jack.key) end
        end
      end
      if said.use then use (said.use) end
      default_metadata ():set (0, "bros.mic", nil, nil)
      event:get_source ():call ("schedule-rescan", "default-nodes")
    elseif said.name and said.name ~= written and said.name ~= (current or ""):gsub ("#jack$", "") then
      use (said.name)
    end
  end
}:register ()

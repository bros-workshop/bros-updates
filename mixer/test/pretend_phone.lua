-- A pretend phone for the private test graph (t_names.py). It pushes the event WirePlumber's Bluetooth monitor pushes when
-- a phone starts to play here, and makes a harmless node where the monitor would make the Bluetooth one. WirePlumber's own
-- name-node.lua and BrOS's phones.lua do the rest, as they do for a real phone.
--   metadata "test.phone" = { "profile": "a2dp-source" | "headset-audio-gateway", "codec": "AAC", "end": "source" | "sink" }

cutils = require ("common-utils")
nodes = {}

SimpleEventHook {
  name = "test/phone",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "metadata-changed" }, Constraint { "metadata.name", "=", "default" },
      Constraint { "event.subject.key", "=", "test.phone" },
    },
  },
  execute = function (event)
    local value = event:get_properties () ["event.subject.value"]
    local told = value and Json.Raw (value):parse ()
    if not told or told.gone then
      for _, node in ipairs (nodes) do
        node:request_destroy ()
      end
      nodes = {}
      return
    end
    local source = event:get_source ()
    local phone = cutils.get_object_manager ("device"):lookup { Constraint { "device.form-factor", "=", "phone", type = "pw" } }
    local e = source:call ("create-event", "create-bluez-device-node", phone, nil)
    e:set_data ("node-properties", Properties {
      ["api.bluez5.profile"] = told.profile, ["api.bluez5.codec"] = told.codec, ["api.bluez5.address"] = "00:00:5E:00:53:0A",
      ["media.name"] = told ["end"] == "source" and "Test iPhone (codec " .. told.codec .. ")" or "Test iPhone",
    })
    e:set_data ("factory", told ["end"] == "source" and told.profile == "a2dp-source" and "api.bluez5.a2dp.source"
      or "api.bluez5.sco." .. told ["end"])
    e:set_data ("node-sub-id", 1)
    EventDispatcher.push_event (e)
  end
}:register ()

SimpleEventHook {
  name = "monitor/bluez/create-node",
  after = "monitor/bluez/name-node",
  interests = { EventInterest { Constraint { "event.type", "=", "create-bluez-device-node" } } },
  execute = function (event)
    local p = event:get_data ("node-properties")
    local plays = event:get_data ("factory"):find ("source")
    p ["factory.name"] = "support.null-audio-sink"
    p ["media.class"] = plays and "Stream/Output/Audio" or "Stream/Input/Audio"
    p ["audio.position"] = "[ FL FR ]"
    p ["device.id"] = nil
    local node = Node ("adapter", p)
    node:activate (Features.ALL, function (n, err) if err then print ("pretend phone: " .. tostring (err)) end end)
    table.insert (nodes, node)
  end
}:register ()

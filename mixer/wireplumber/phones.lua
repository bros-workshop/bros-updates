-- BrOS: what one phone plays here, and what it hears, keeps one name.
--
-- WirePlumber files a sound's volume and output under what the sound calls itself, and a phone's sound calls itself
-- "iPhone (codec AAC)" for music and "iPhone (codec LC3-24kHz)" in a call. So a phone moved to the headphones during a
-- call was back on the speakers with the next song. Named by its address, it is the same phone every time.

SimpleEventHook {
  name = "bros/name-phone",
  after = "monitor/bluez/name-node",
  before = "monitor/bluez/create-node",
  interests = {
    EventInterest { Constraint { "event.type", "=", "create-bluez-device-node" } },
  },
  execute = function (event)
    local node = event:get_data ("node-properties")
    -- WirePlumber connects a sound by itself only when it comes from a phone. A headset's node waits for apps.
    if node ["node.autoconnect"] and node ["api.bluez5.address"] then
      node ["application.id"] = "bluetooth." .. node ["api.bluez5.address"]:gsub (":", "_"):upper ()
      node ["application.name"] = node ["node.description"]
      event:set_data ("node-properties", node)
    end
  end
}:register ()

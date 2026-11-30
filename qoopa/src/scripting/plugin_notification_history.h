#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace scripting {

  inline constexpr char kTopShelfHistoryPanel[] = "hyprbro/topshelf:notifications";

  struct PluginNotificationHistoryRow {
    std::uint32_t id = 0;
    std::uint64_t serial = 0;
    std::int64_t receivedMs = 0;
    std::uint8_t urgency = 0;
    bool active = false;
    bool seen = false;
    std::string app;
    std::string title;
    std::string body;
    std::string desktopEntry;
    std::string category;
    std::string searchText;
    std::vector<std::string> actions; // Invokable key/label pairs.
  };

  struct PluginNotificationHistory {
    std::uint64_t revision = 0;
    std::uint64_t managerSerial = 0;
    bool dnd = false;
    bool showActions = false;
    bool storageReady = false;
    bool storageNeedsRecovery = false;
    int retentionHours = 0;
    std::vector<PluginNotificationHistoryRow> rows;
  };

} // namespace scripting

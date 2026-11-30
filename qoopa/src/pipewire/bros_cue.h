#pragma once

#include <cstdlib>
#include <cstring>
#include <poll.h>
#include <string>
#include <string_view>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

namespace bros {

  // The receiver may play only after the second packet. If it replies too late,
  // closing the connection leaves native playback as the sole owner.
  inline bool consumeCue(std::string_view cue) {
    const char* runtime = std::getenv("XDG_RUNTIME_DIR");
    if (runtime == nullptr || runtime[0] != '/') {
      return false;
    }
    const std::string path = std::string(runtime) + "/hyprbro-boombox/shell";
    sockaddr_un address{};
    if (path.size() >= sizeof(address.sun_path)) {
      return false;
    }
    address.sun_family = AF_UNIX;
    std::memcpy(address.sun_path, path.c_str(), path.size() + 1);

    struct Connection {
      int fd = ::socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
      ~Connection() {
        if (fd >= 0) {
          ::close(fd);
        }
      }
    } connection;
    const int fd = connection.fd;
    if (fd < 0 || ::connect(fd, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) != 0) {
      return false;
    }

    const auto send = [fd](std::string_view packet) {
      return ::send(fd, packet.data(), packet.size(), MSG_NOSIGNAL) == static_cast<ssize_t>(packet.size());
    };
    if (!send(cue)) {
      return false;
    }

    constexpr int readinessTimeoutMs = 15;
    pollfd reply{fd, POLLIN, 0};
    if (::poll(&reply, 1, readinessTimeoutMs) != 1 || (reply.revents & POLLIN) == 0) {
      return false;
    }
    char packet[6];
    return ::recv(fd, packet, sizeof(packet), MSG_TRUNC) == 5
        && std::string_view(packet, 5) == "ready" && send("play");
  }

} // namespace bros

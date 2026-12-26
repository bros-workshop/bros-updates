// phone-door: lets the home network reach Phone's port for as long as Phone holds the line. SECURITY.md says why it's built
// this way.
//
// Somebody connects to /run/bros-phone-door.sock and systemd starts this. It never reads a byte. It looks at the kernel and at
// logind, opens the door, says so, and waits for the line to end. The door is an nftables table that belongs to this program's
// own socket: when this program ends, however it ends, the kernel takes the table away.
//
// On its own the table opens nothing. It marks a phone's first packet, and one fixed line in ufw's chain (the unit puts it
// there) lets a marked packet for this port in.
#include <arpa/inet.h>
#include <errno.h>
#include <ifaddrs.h>
#include <linux/capability.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <nftables/libnftables.h>
#include <poll.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <systemd/sd-daemon.h>
#include <systemd/sd-login.h>
#include <unistd.h>

#define TABLE "bros_phone"
#define PORT 2767
#define MARK "0x42524f53"

// Is this the person whose session is on the screen?
static bool at_the_screen(uid_t who) {
    char *session = NULL, *class = NULL;
    uid_t there = 0;
    bool yes = who >= 1000 && sd_seat_get_active("seat0", &session, &there) >= 0 && there == who
               && sd_session_get_class(session, &class) >= 0 && !strcmp(class, "user");
    free(session);
    free(class);
    return yes;
}

// The last part of a link in the card's folder: its driver, or what it's plugged into.
static bool end_of(const char *card, const char *link, char name[64]) {
    char path[128], to[512];
    snprintf(path, sizeof path, "/sys/class/net/%s/%s", card, link);
    ssize_t size = readlink(path, to, sizeof to - 1);
    if (size <= 0) return false;
    to[size] = 0;
    const char *last = strrchr(to, '/');
    return snprintf(name, 64, "%s", last ? last + 1 : to) < 64;
}

// A Wi-Fi or cable card. Tunnels, bridges, containers and virtual PCs have no device behind them. A phone on a USB cable has
// one, and uses the general USB drivers. So does the odd dock, and it stays out too.
static bool real_card(const char *card) {
    static const char *const adapters[] = { "r8152", "ax88179_178a", "asix", "aqc111", "lan78xx", "smsc95xx", "smsc75xx" };
    char driver[64], bus[64], radio[64];
    if (!end_of(card, "device/driver", driver) || !end_of(card, "device/subsystem", bus)) return false;
    if (strcmp(bus, "usb") || end_of(card, "phy80211", radio)) return true;
    for (size_t i = 0; i < sizeof adapters / sizeof *adapters; i++) if (!strcmp(driver, adapters[i])) return true;
    return false;
}

static bool private_address(uint32_t ip) {
    return ip >> 24 == 10 || ip >> 20 == (172 << 4 | 1) || ip >> 16 == (192 << 8 | 168);
}

// How often the card lost or found its network. Another Wi-Fi with the same numbers still counts as another one.
static unsigned changes(const char *card) {
    char path[128];
    unsigned count = 0;
    snprintf(path, sizeof path, "/sys/class/net/%s/carrier_changes", card);
    FILE *file = fopen(path, "re");
    if (file) {
        if (fscanf(file, "%u", &count) != 1) count = 0;
        fclose(file);
    }
    return count;
}

// The whole door, written out for the network as it is now. False when there's no home network to open it for.
static bool door(char *text, size_t size, uid_t who) {
    struct ifaddrs *all;
    int doors = 0, used = snprintf(text, size, "add table ip " TABLE " { flags owner; }\n"
                                   "add chain ip " TABLE " door { type filter hook prerouting priority mangle; }\n");
    if (getifaddrs(&all) < 0) return false;
    for (const struct ifaddrs *i = all; i && (size_t)used < size; i = i->ifa_next) {
        const unsigned need = IFF_UP | IFF_RUNNING, never = IFF_LOOPBACK | IFF_POINTOPOINT;
        if (!i->ifa_addr || i->ifa_addr->sa_family != AF_INET || !i->ifa_netmask || (i->ifa_flags & (need | never)) != need) continue;
        struct in_addr ours = ((const struct sockaddr_in *)(const void *)i->ifa_addr)->sin_addr;
        uint32_t mask = ntohl(((const struct sockaddr_in *)(const void *)i->ifa_netmask)->sin_addr.s_addr);
        struct in_addr net = { htonl(ntohl(ours.s_addr) & mask) };
        int bits = __builtin_popcount(mask);
        unsigned card = if_nametoindex(i->ifa_name);
        char here[INET_ADDRSTRLEN], from[INET_ADDRSTRLEN];
        if (!card || bits < 16 || bits > 30 || !private_address(ntohl(ours.s_addr)) || !real_card(i->ifa_name)) continue;
        inet_ntop(AF_INET, &ours, here, sizeof here);
        inet_ntop(AF_INET, &net, from, sizeof from);
        used += snprintf(text + used, size - (size_t)used,
                         "add rule ip " TABLE " door iif %u ip saddr %s/%d ip daddr %s tcp dport %d ct state new "
                         "socket cgroupv2 level 2 \"user.slice/user-%u.slice\" meta mark set " MARK " comment \"%u\"\n",
                         card, from, bits, here, PORT, who, changes(i->ifa_name));
        doors++;
    }
    freeifaddrs(all);
    return doors && (size_t)used < size;
}

// The one right this has is for opening. From here on it only holds a socket.
static bool give_up_rights(void) {
    struct __user_cap_header_struct who = { _LINUX_CAPABILITY_VERSION_3, 0 };
    struct __user_cap_data_struct none[2] = { 0 };
    return syscall(SYS_capset, &who, none) == 0;
}

// Opens the door and stays until it has to shut.
static void hold(int line, uid_t who) {
    static char opened[4096], now[4096];
    sd_login_monitor *seats = NULL;
    const struct sockaddr_nl links = { .nl_family = AF_NETLINK, .nl_groups = RTMGRP_LINK | RTMGRP_IPV4_IFADDR };
    int news = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC | SOCK_NONBLOCK, NETLINK_ROUTE);
    // The bells first and the look after, so nothing changes unseen in between.
    if (shutdown(line, SHUT_RD) < 0 || news < 0 || bind(news, (const struct sockaddr *)&links, sizeof links) < 0
        || sd_login_monitor_new("seat", &seats) < 0) return;
    if (!at_the_screen(who) || !door(opened, sizeof opened, who)) { fputs("Shut: no home network.\n", stderr); return; }
    struct nft_ctx *nft = nft_ctx_new(NFT_CTX_DEFAULT);
    if (!nft || nft_run_cmd_from_buffer(nft, opened) || !give_up_rights() || send(line, "open\n", 5, MSG_NOSIGNAL) != 5) return;
    // Asking for no event leaves only the end of the line.
    struct pollfd bells[] = { { line, 0, 0 }, { news, POLLIN, 0 }, { sd_login_monitor_get_fd(seats), POLLIN, 0 } };
    for (;;) {
        if (poll(bells, 3, -1) < 0 && errno != EINTR) return;
        if (bells[0].revents) return;
        char drop[8192];
        while (recv(news, drop, sizeof drop, 0) > 0);   // Which change it was doesn't matter. We look again.
        sd_login_monitor_flush(seats);
        if (!at_the_screen(who) || !door(now, sizeof now, who) || strcmp(now, opened)) {
            fputs("Shut: the network or the person changed.\n", stderr);
            return;
        }
    }
}

int main(void) {
    struct pollfd queue = { SD_LISTEN_FDS_START, POLLIN, 0 };
    struct ucred who;
    socklen_t size = sizeof who;
    if (sd_listen_fds(1) != 1) return 1;
    if (!access("/run/bros-phone-door-asleep", F_OK)) return 0;   // The PC is on its way to sleep.
    // Somebody who isn't at the screen is hung up on, and the next in the queue gets a turn. Nobody can block the queue by knocking.
    while (poll(&queue, 1, 0) == 1) {
        int line = accept4(queue.fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
        if (line < 0 || getsockopt(line, SOL_SOCKET, SO_PEERCRED, &who, &size) < 0) break;
        if (at_the_screen(who.uid)) {
            hold(line, who.uid);
            break;
        }
        close(line);
    }
    return 0;   // And with that the door is gone.
}

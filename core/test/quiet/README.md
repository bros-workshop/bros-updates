# The quiet proof

BrOS promises privacy by default (owner, 2026-12-13): a fresh desktop sends nothing to anyone unless the person
asked. "Anything we built on purpose is exempt, anything that's a holdover gets scrutiny for necessity." This folder
proves it by running BrOS where nothing can leave and recording everything that tries.

A run is the authority; the inventory written from reading the code is only its index. The first run found a
currency-rate host (api.coinbase.com) that no search of the source had listed, so trust a run over a grep.

## The jail (`netjail.sh`)

- New user, mount and network namespaces. The only interfaces are loopback and a dummy device, which is connected to
  nothing. There is no veth, bridge or tunnel to the host, so no packet can leave, whatever runs inside.
- All of `/run` is covered with an empty tmpfs and checked to hold no socket, before and after the run. The host's name
  service (`/run/systemd/resolve/io.systemd.Resolve`), nscd, avahi and the system bus would otherwise make lookups or
  requests for the jail outside it. `nsswitch.conf` is reduced to `files myhostname dns` and `resolv.conf` points at the
  recorder.
- nftables rewrites every outgoing TCP and UDP destination to the recorder (`netrec.py`) and remembers each original
  destination in a set (`nft-seen.txt`). The recorder logs every name looked up (and answers with a sink address, so the
  client goes on to connect and announce its TLS server name or HTTP Host), every connection and every datagram.
  Nothing is forwarded and no lookup reaches a real resolver.
- A self-test runs first and must pass: a lookup, an HTTP Host, a TLS server name to a literal IPv4 address, UDP and
  IPv6 must all land in the record. Interfaces are listed through netlink (the inherited `/sys` shows the host's).

## The runs

- `session.sh OUT` — a fresh-install desktop shell (the shipped `core/base/noctalia/config.toml`, the Top Shelf
  install, the erase installer's `bros-welcome.toml`) in a nested Hyprland, private buses, host devices masked. It idles
  `QUIET_IDLE` seconds (default 600; nothing clicks, nothing is captured), then `tour.sh` opens every shell panel, every
  control-center tab, Settings and every Top Shelf panel. The idle holds no lock; the three-minute tour takes the
  lanes' nested lock through `nested-run`. Needs a parent Wayland display.
  `tools/testguard run env QUIET_IDLE=60 bash core/test/quiet/session.sh OUT` (the guard passes only a few variables
  through, so set them inside it). `QUIET_OFFLINE=1` turns on the shell's offline mode, under which nothing at all
  may be attempted (the stock shell still cloned its plugin repositories from GitHub).
- `cli.sh OUT` — a fresh `bro install` into a throwaway home, then `bro`, help, `what can I say`, `update status` and
  the daily update job, with the AGENTS.md probing stubs; fails if the install scheduled the update check.
- `judge.py` attributes every attempt to a phase and a host and compares with `allowed.json`. Exit 0 only if nothing
  else was attempted.

## The allowed list

`allowed.json` lists requests a run may make, each with the phase it may happen in, what the person did, and the commit
that built it on purpose. The default session and command-line runs click nothing that asks for the network, so the
list is empty: any request is a failure. Adding an entry is a privacy decision; say so in the commit message.

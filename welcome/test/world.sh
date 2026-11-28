# shellcheck shell=bash
# Welcome's test world. Source me, then `world_setup OUTDIR`. Afterwards:
#   $TR    a test root: core + longboard + send + lingo + topshelf + welcome (+ the other components' catalogs)
#   $SB    a sandbox HOME (all four XDG dirs inside it), with LongBoard's deck ridden once (golden-era)
#   wenv   the env -i prefix that runs anything inside that world: `wenv python3 …`
# No variable of the real home survives into the world.
_wd_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$_wd_dir/../.." && pwd)"

world_setup() { # OUTDIR
    local wo="$1"
    mkdir -p "$wo"
    SB="$wo/home"; TR="$wo/root"
    rm -rf "$SB" "$TR"
    mkdir -p "$SB/.config/hyprbro" "$SB/.local/share" "$SB/.local/state/hyprbro" "$SB/.cache" "$SB/.local/bin" "$TR"
    for c in bin core longboard send lingo topshelf welcome bouncer drip kickflip fit zone lift peaceout fluid pacer dropin roam arcade boombox rain; do
        [ -e "$REPO/$c" ] && ln -s "$REPO/$c" "$TR/$c"
    done
    # Stage current owner pages like their install hooks do; installed pages take precedence over fallbacks.
    local pages="$SB/.local/share/hyprbro/customize" page
    mkdir -p "$pages"
    for page in "$TR"/*/customize/*.json; do
        sed "s|{root}|$TR|g" "$page" >"$pages/${page##*/}"
    done
    # a synthetic laptop rig in Spotter's schema, so the rig chips and tier rules have something to read
    cat >"$SB/.config/hyprbro/rig.json" <<'EOF'
{"schema": 1, "tier": "solid", "tier_why": "integrated GPU, 8 threads, 11 GiB RAM",
 "caps": {"gestures": true, "battery": true, "displaylink": false, "hidpi": true, "multi_monitor": false},
 "now": {"monitors": 1, "touchpad": true, "on_ac": true}, "machine": {"chassis": "laptop"}}
EOF
    # LongBoard is "installed" here so its deck hook runs (and only its own)
    mkdir -p "$SB/.local/state/hyprbro/installed"
    printf 'name=longboard\n' >"$SB/.local/state/hyprbro/installed/longboard"
    WENV=(env -i PATH=/usr/bin:/bin HOME="$SB" USER="${USER:-tester}" LANG=C.UTF-8
          XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_STATE_HOME="$SB/.local/state" XDG_CACHE_HOME="$SB/.cache"
          XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
          HYPRBRO_ROOT="$TR" HYPRBRO_TEST=1 WELCOME_BRO="$TR/welcome/test/fakebro.py" TMPDIR="$wo/tmp")
    mkdir -p "$wo/tmp"
    wenv "$TR/bin/bro" deck ride golden-era --no-hooks >"$wo/ride0.log" 2>&1 || true
}

wenv() { "${WENV[@]}" "$@"; }

# canary: the real home's HyprBro files must be byte-identical before and after a test
canary() { # FILE
    {
        for f in "$HOME/.config/hyprbro/deck-overrides.json" "$HOME/.config/hyprbro/topshelf.json" "$HOME/.config/hyprbro/zone.toml" \
                 "$HOME/.local/state/hyprbro/deck.json" "$HOME/.local/state/hyprbro/longboard/current"; do
            [ -e "$f" ] && sha256sum "$f"
        done
        ls -la "$HOME/.local/state/hyprbro/" 2>/dev/null | awk '{print $NF}' | sort
        [ -e "$HOME/.local/state/hyprbro/welcome" ] && echo "LIVE WELCOME STATE EXISTS"
    } >"$1"
}

#!/usr/bin/env bash
# Check partial damage through a fixed probe, then compare its displaced footprint with a full repaint.
set -euo pipefail
EFFECT=probe PROBE_TOP= PROBE_GLITCH=1 REPAINT=1 exec "$(dirname "$0")/distort.sh"

# testguard: source this as the first statement of every shell test.
#   . tools/testguard.sh
# Fail closed: exits 3 unless HYPRBRO_TEST_SANDBOX names a valid disposable home
# inside the test jail (no host socket under /run, no non-lo interface unless the jail marker allows net).
# POSIX sh. After env -i restore omitted paths from the launcher's read-only
# marker. Keep every explicit path for the usual validation in the subshell.
if [ -z "${HYPRBRO_TEST_SANDBOX+x}" ] && [ -f /run/.hyprbro-test-jail ] && [ ! -L /run/.hyprbro-test-jail ]; then
  HYPRBRO_TEST_SANDBOX=$(sed -n '2p' /run/.hyprbro-test-jail)
  export HYPRBRO_TEST_SANDBOX
  export HYPRBRO_NO_LIVE="${HYPRBRO_NO_LIVE-1}"
  export HYPRBRO_TEST_RUNTIME="${HYPRBRO_TEST_RUNTIME-$(sed -n '3p' /run/.hyprbro-test-jail)}"
  export HOME="${HOME-$HYPRBRO_TEST_SANDBOX/home}"
  export XDG_CONFIG_HOME="${XDG_CONFIG_HOME-$HOME/.config}" XDG_STATE_HOME="${XDG_STATE_HOME-$HOME/.local/state}"
  export XDG_DATA_HOME="${XDG_DATA_HOME-$HOME/.local/share}" XDG_CACHE_HOME="${XDG_CACHE_HOME-$HOME/.cache}"
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR-$HYPRBRO_TEST_RUNTIME}" TMPDIR="${TMPDIR-$HYPRBRO_TEST_SANDBOX/tmp}"
fi
if ! (
  IFS='
'
  fail() {
    printf '%s\n' "hyprbro test guard: refusing to run outside a disposable home ($1=$2); run it as: tools/testguard run <command...>" >&2
    exit 1
  }
  jailfail() {
    printf '%s\n' "hyprbro test guard: $1" >&2
    exit 1
  }
  inside() {
    case $2 in
      /*) ;;
      *) fail "$1" "$2" ;;
    esac
    r=$(realpath -m -- "$2" 2>/dev/null) || fail "$1" "$2"
    case $r in
      "$sb"|"$sb"/*) return 0 ;;
    esac
    fail "$1" "$2"
  }
  runtime_inside() {
    case $2 in
      /*) ;;
      *) fail "$1" "$2" ;;
    esac
    r=$(realpath -m -- "$2" 2>/dev/null) || fail "$1" "$2"
    case $r in
      "$sb"|"$sb"/*) return 0 ;;
    esac
    if [ -n "$rt" ]; then
      case $r in
        "$rt"|"$rt"/*) return 0 ;;
      esac
    fi
    fail "$1" "$2"
  }

  raw=${HYPRBRO_TEST_SANDBOX-}
  case $raw in
    /*) ;;
    *) fail HYPRBRO_TEST_SANDBOX "$raw" ;;
  esac
  [ -d "$raw" ] || fail HYPRBRO_TEST_SANDBOX "$raw"
  sb=$(realpath -e -- "$raw" 2>/dev/null) || fail HYPRBRO_TEST_SANDBOX "$raw"
  [ -n "$sb" ] && [ "$sb" != / ] || fail HYPRBRO_TEST_SANDBOX "$raw"

  stamp=$(cat -- "$sb/.hyprbro-test-sandbox" 2>/dev/null) || stamp=
  [ "$stamp" = "$sb" ] || fail HYPRBRO_TEST_SANDBOX "$raw"

  rh=$(getent passwd "$(id -u)" 2>/dev/null | cut -d: -f6)
  if [ -n "$rh" ]; then
    rh=$(realpath -m -- "$rh" 2>/dev/null) || rh=
  fi
  [ -n "$rh" ] && [ "$rh" != / ] || fail HYPRBRO_TEST_SANDBOX "$raw"
  case $sb in
    "$rh"|"$rh"/*) fail HYPRBRO_TEST_SANDBOX "$raw" ;;
  esac

  # Short runtime dir (HYPRBRO_TEST_RUNTIME): valid only when stamped with $sb.
  rawrt=${HYPRBRO_TEST_RUNTIME-}
  rt=
  if [ -n "$rawrt" ]; then
    case $rawrt in
      /*) ;;
      *) fail HYPRBRO_TEST_RUNTIME "$rawrt" ;;
    esac
    rt=$(realpath -e -- "$rawrt" 2>/dev/null) || fail HYPRBRO_TEST_RUNTIME "$rawrt"
    [ -d "$rt" ] && [ "$rt" != / ] || fail HYPRBRO_TEST_RUNTIME "$rawrt"
    stamp=$(cat -- "$rt/.hyprbro-test-sandbox" 2>/dev/null) || stamp=
    [ "$stamp" = "$sb" ] || fail HYPRBRO_TEST_RUNTIME "$rawrt"
  fi

  for v in HOME XDG_CONFIG_HOME XDG_STATE_HOME XDG_DATA_HOME XDG_CACHE_HOME; do
    eval "val=\${$v-}"
    inside "$v" "$val"
  done
  eval "val=\${XDG_RUNTIME_DIR-}"
  runtime_inside XDG_RUNTIME_DIR "$val"

  for v in $(env | sed -n 's/^\(HYPRBRO_[A-Za-z0-9_]*\)=\/.*$/\1/p'); do
    case $v in
      HYPRBRO_ROOT|HYPRBRO_TEST_SANDBOX|HYPRBRO_REPO|HYPRBRO_TEST_RUNTIME|*_BIN|*_EXE) continue ;;
    esac
    eval "val=\${$v}"
    inside "$v" "$val"
  done

  # Evidence, not environment: a host socket under /run, or a non-lo interface
  # without the net opt-out in the jail's marker file, means this is not the jail.
  # Sockets under /run, /tmp, /var/tmp, /dev/shm; the guard's own sandbox and runtime dirs are exempt. With
  # no interface but lo, so is a /tmp, /var/tmp or /dev/shm socket bound in this network namespace (a test's
  # own private bus); the host's sockets are not listed in this namespace's /proc/net/unix.
  ifc=$(sed -n '3,$p' /proc/net/dev 2>/dev/null | cut -d: -f1 | tr -d ' ' | grep -v '^lo$' | head -n 1)
  [ -r /proc/net/dev ] || jailfail "cannot read /proc/net/dev"
  mine=
  if [ -z "$ifc" ]; then
    mine=$(while IFS=" " read -r _ _ _ _ _ _ _ p; do printf '%s\n' "$p"; done </proc/net/unix 2>/dev/null)
  fi
  found=$(find /run /tmp /var/tmp /dev/shm -type s 2>/dev/null | while IFS= read -r p; do
    case $p in "$sb"/*) continue ;; esac
    if [ -n "$rt" ]; then
      case $p in "$rt"/*) continue ;; esac
    fi
    case $p in
      /run/*) ;;
      *) printf '%s\n' "$mine" | grep -qxF -- "$p" && continue ;;
    esac
    printf '%s\n' "$p"
    break
  done)
  [ -z "$found" ] || jailfail "host socket reachable inside the test jail: $found"
  allow=
  if [ -f /run/.hyprbro-test-jail ] && [ ! -L /run/.hyprbro-test-jail ]; then
    allow=$(sed -n '1p' /run/.hyprbro-test-jail 2>/dev/null) || allow=
  fi
  case ,$allow, in
    *,net,*)
      # A net claim is believed only when the namespace shows a host interface.
      [ -n "$ifc" ] || jailfail "the jail marker allows net, but this network namespace shows no host interface; the marker is not the launcher's (refusing)"
      ;;
    *)
      [ -z "$ifc" ] || jailfail "host network interface reachable inside the test jail: $ifc"
      ;;
  esac
); then
  exit 3
fi

# HyprBro lingo for bash: prompt segment (deck · level), CTRL+Space move palette, `bro` alone = palette.
# Active in the HyprBro terminal, or everywhere with HYPRBRO_LINGO_EVERYWHERE=1 set before sourcing it from
# ~/.bashrc (installed copy: source ~/.config/hyprbro/lingo/bro.bash). TAB completion comes from
# ~/.local/share/bash-completion/completions/bro (bash-completion loads it by itself).
[[ $- == *i* ]] || return 0
[[ -n ${__bro_lingo_loaded:-} ]] && return 0
__bro_dispatch=$(type -P bro) || __bro_dispatch=${HYPRBRO_ROOT:-}/bin/bro
__bro_root=$("$__bro_dispatch" --root-path 2>/dev/null) || return 0
[[ -d $__bro_root/lingo ]] || return 0
export HYPRBRO_ROOT=$__bro_root
unset __bro_dispatch __bro_root
__bro_lingo_loaded=1
__bro_lingo=$HYPRBRO_ROOT/lingo
__bro_state=${HYPRBRO_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/hyprbro}
# completions if bash-completion didn't load them
# shellcheck source=/dev/null
complete -p bro >/dev/null 2>&1 || source <("$__bro_lingo/bin/bro-lingo" gen bash) 2>/dev/null
# the cosmetics (prompt segment, welcome) only in the shell the HyprBro terminal started (term.bashrc sets
# __bro_term_shell, not exported), on a real terminal, never over SSH; the palette key may be opted into anywhere
__bro_cosmetic=0
[[ -n ${__bro_term_shell:-} && -t 0 && -t 1 && -z ${SSH_CONNECTION:-} && -z ${SSH_TTY:-} ]] && __bro_cosmetic=1
[[ $__bro_cosmetic == 1 || -n ${HYPRBRO_LINGO_EVERYWHERE:-} ]] || return 0

__bro_segment() {
  if [[ -e $__bro_state/bailed ]]; then printf '\[\e[1;31m\]⏻ bailed\[\e[0m\] '; return; fi
  local deck lvl s=""
  [[ -r $__bro_state/longboard/current ]] && deck=$(<"$__bro_state/longboard/current")
  [[ -r $__bro_state/send ]] && lvl=$(<"$__bro_state/send")
  [[ -n $deck ]] && s+="\[\e[35m\]◆ $deck\[\e[0m\]"
  case $lvl in
    full-send) s+=" \[\e[36m\]▶ full-send\[\e[0m\]" ;;
    chill) s+=" \[\e[32m\]≈ chill\[\e[0m\]" ;;
    locked-in) s+=" \[\e[34m\]◎ locked-in\[\e[0m\]" ;;
  esac
  printf '%s ' "$s"
}
if [[ $__bro_cosmetic == 1 ]]; then
  __bro_ps1_orig=${__bro_ps1_orig:-$PS1}
  __bro_prompt() { PS1="$(__bro_segment)$__bro_ps1_orig"; }
  PROMPT_COMMAND="__bro_prompt${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
fi

__bro_palette_bash() {
  local q=""
  [[ $READLINE_LINE =~ ^[[:space:]]*bro([[:space:]]|$) ]] && { q=${READLINE_LINE#*bro}; q=${q# }; }
  local out
  out=$("$__bro_lingo/bin/bro-palette" --print --query "$q") && [[ -n $out ]] && { READLINE_LINE="$out "; READLINE_POINT=${#READLINE_LINE}; }
}
bind -x '"\C-@": __bro_palette_bash'

bro() {
  if (( $# == 0 )) && [[ -t 0 && -t 1 ]]; then "$__bro_lingo/bin/bro-palette"; else command bro "$@"; fi
}
if [[ $__bro_cosmetic == 1 && -z ${HYPRBRO_NO_WELCOME:-} ]]; then  # the welcome: art sized to this window, the prompt on the last line
  __cfg=${HYPRBRO_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/hyprbro}
  __pref=; [[ -r $__cfg/lingo/welcome ]] && read -r __pref <"$__cfg/lingo/welcome"
  if [[ $__pref != off ]]; then
    shopt -s checkwinsize; : "${COLUMNS:=$(tput cols 2>/dev/null || echo 80)}" "${LINES:=$(tput lines 2>/dev/null || echo 24)}"
    __p=${PS1@P}; __n=${__p//[^$'\n']/}; __r=$(( ${#__n} + 1 ))
    __c=${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/lingo/welcome/next-${COLUMNS}x${LINES}-$__r.ans
    if [[ -r $__c ]]; then cat "$__c"; else "$__bro_lingo/bin/bro-lingo" welcome --show --cols "$COLUMNS" --rows "$LINES" --reserve "$__r"; fi
    # bash has no preexec hook to stop a light band in time: static here, the next piece drawn in the background
    (LINGO_NO_ANIM=1 "$__bro_lingo/bin/bro-lingo" welcome --after --cols "$COLUMNS" --rows "$LINES" --reserve "$__r" >/dev/null 2>&1 &)
  fi
  unset __cfg __pref __p __n __r __c
fi

# ---- "Next up": a sentence a finished command left for this terminal (bro tutorial's next part). bash can't
# pre-type a line, so it goes into the history: the up arrow brings it back. Fresh (2 min), this tty, `bro` only.
if [[ $__bro_cosmetic == 1 ]]; then
  __bro_next_command() {
    local f=${XDG_RUNTIME_DIR:-/tmp/hyprbro-$UID}/hyprbro/lingo/next-command
    local -a l=()
    [[ -r $f ]] || return 0
    mapfile -t l <"$f"
    [[ ${l[0]:-} == "$(tty 2>/dev/null)" ]] || return 0
    rm -f -- "$f"
    (( $(date +%s) - ${l[1]:-0} < 120 )) || return 0
    [[ ${l[2]:-} =~ ^bro\ [a-z\'\ ]+$ ]] || return 0
    history -s -- "${l[2]}"
    printf '\e[2m(up arrow: %s)\e[0m\n' "${l[2]}"
  }
  PROMPT_COMMAND="__bro_next_command${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
fi

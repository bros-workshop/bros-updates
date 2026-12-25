# HyprBro lingo for zsh: TAB completions everywhere you source this; prompt segment (deck · level), CTRL+Space
# move palette and `bro` alone = palette only in the HyprBro terminal, or everywhere with
# HYPRBRO_LINGO_EVERYWHERE=1 set before sourcing. Opt in from ~/.zshrc (installed copy):
#   source ~/.config/hyprbro/lingo/bro.zsh
[[ -o interactive ]] || return 0
(( ${+__bro_lingo_loaded} )) && return 0
__bro_dispatch=${commands[bro]:-${HYPRBRO_ROOT:-}/bin/bro}
__bro_root=$("$__bro_dispatch" --root-path 2>/dev/null) || return 0
[[ -d $__bro_root/lingo ]] || return 0
export HYPRBRO_ROOT=$__bro_root
unset __bro_dispatch __bro_root
typeset -g __bro_lingo_loaded=1
typeset -g __bro_lingo=$HYPRBRO_ROOT/lingo
typeset -g __bro_state=${HYPRBRO_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/hyprbro}

# ---- completions (works with or without compinit already run)
_bro_lingo_comp=${XDG_DATA_HOME:-$HOME/.local/share}/zsh/site-functions
[[ -r $_bro_lingo_comp/_bro ]] && fpath=($_bro_lingo_comp $fpath)
if (( ${+functions[compdef]} )); then
  if [[ -r $_bro_lingo_comp/_bro ]]; then autoload -Uz _bro && compdef _bro bro
  else source <("$__bro_lingo/bin/bro-lingo" gen zsh) 2>/dev/null; fi
fi
unset _bro_lingo_comp

# the cosmetics (rainbow, shimmer, welcome, prompt segment) only in the shell the HyprBro terminal started: its
# ZDOTDIR sets __bro_term_shell (not exported — tool/agent shells and subshells inside it inherit HYPRBRO_TERM but
# not this), on a real terminal, never over SSH. The palette key and `bro` alone may be opted into anywhere.
typeset -gi __bro_cosmetic=0
# ($TTY, not -t 0/1: p10k's instant prompt points stdin and stdout elsewhere while .zshrc runs)
(( ${+__bro_term_shell} )) && [[ -n $TTY && -z $SSH_CONNECTION && -z $SSH_TTY ]] && __bro_cosmetic=1
(( __bro_cosmetic )) || [[ -n $HYPRBRO_LINGO_EVERYWHERE ]] || return 0

# ---- CTRL+Space: the move palette (the pick lands on the command line)
__bro_palette_widget() {
  local q=""
  [[ $BUFFER =~ '^[[:space:]]*bro([[:space:]]|$)' ]] && q=${BUFFER#*bro} && q=${q## #}
  local out
  out=$("$__bro_lingo/bin/bro-palette" --print --query "$q") && [[ -n $out ]] && { BUFFER="$out "; CURSOR=$#BUFFER; }
  zle reset-prompt
}
zle -N __bro_palette_widget
bindkey '^@' __bro_palette_widget

# ---- `bro` alone opens the palette
bro() {
  if (( $# == 0 )) && [[ -t 0 && -t 1 ]]; then "$__bro_lingo/bin/bro-palette"; else command bro "$@"; fi
}

(( __bro_cosmetic )) || return 0

# ---- prompt segment (plain file reads)
__bro_segment() {
  if [[ -e $__bro_state/bailed ]]; then print -n '%B%F{red}⏻ bailed%f%b'; return; fi
  local deck lvl seg= i n k f=$__bro_state/lingo/rainbow
  local -a prompt_rb
  [[ -r $f ]] && prompt_rb=("${(@f)$(<$f)}")
  (( ${#prompt_rb} )) || prompt_rb=('#ff4545' '#ff922b' '#ffdf44' '#45da72' '#38d9de' '#5185ff' '#b669ff')
  [[ -r $__bro_state/longboard/current ]] && deck=$(<$__bro_state/longboard/current)
  [[ -r $__bro_state/send ]] && lvl=$(<$__bro_state/send)
  [[ -n $deck ]] && seg="◆ $deck"
  case $lvl in
    full-send) seg+=' ▶ full-send' ;;
    chill) seg+=' ≈ chill' ;;
    locked-in) seg+=' ◎ locked-in' ;;
  esac
  seg=${seg## }
  n=${#seg}
  for (( i = 1; i <= n; i++ )); do  # along the terminal's gradient
    k=$(( 1 + (i - 1) * (${#prompt_rb} - 1) / (n > 1 ? n - 1 : 1) ))
    print -n "%F{${prompt_rb[k]}}${${seg[i]}//\%/%%}"
  done
  print -n '%f'
}
if (( ${+functions[p10k]} )); then
  prompt_hyprbro() { p10k segment -t "$(__bro_segment)" }
  typeset -ga POWERLEVEL9K_RIGHT_PROMPT_ELEMENTS
  (( ${POWERLEVEL9K_RIGHT_PROMPT_ELEMENTS[(I)hyprbro]} )) || POWERLEVEL9K_RIGHT_PROMPT_ELEMENTS=(hyprbro $POWERLEVEL9K_RIGHT_PROMPT_ELEMENTS)
  (( ${+functions[p10k]} )) && p10k reload 2>/dev/null
else
  setopt prompt_subst
  RPROMPT='$(__bro_segment)'"${RPROMPT:+ $RPROMPT}"
fi

# ---- the live rainbow: `bro` glows in the deck's colors as you type it (a quick shimmer when you hit the space,
# full-send only); once the whole line is something bro understands — a move or a phrasebook sentence — the
# rainbow runs across all of it. Unknown stays plain. Pure zsh (region_highlight), no process per keystroke.
typeset -ga __bro_rb
typeset -gA __bro_span_cache
typeset -gi __bro_phase=0 __bro_truecolor=0
typeset -g __bro_rb_text= __bro_valid_buffer=
typeset -gi __bro_buffer_known=0
case ${LINGO_COLOR:-} in
  truecolor) __bro_truecolor=1 ;;
  16|256) ;;
  *) [[ $COLORTERM == (truecolor|24bit) || $TERM == (*kitty*|*direct*) || -n $KITTY_WINDOW_ID ]] && __bro_truecolor=1 ;;
esac
__bro_rb_load() {
  local f=$__bro_state/lingo/command-rainbow raw
  [[ -r $f ]] || f=$__bro_lingo/catalog/command-rainbow
  raw=$(<$f)
  [[ $raw == $__bro_rb_text ]] && return 0
  __bro_rb_text=$raw
  __bro_rb=("${(@f)raw}")
  __bro_span_cache=()
}
__bro_rb_load
() {
  local d=${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/lingo
  local f=$d/hl-v7.zsh input
  local rebuild=0
  [[ -r $f ]] || rebuild=1
  for input in "$__bro_lingo"/catalog/*.toml(N) "$HYPRBRO_ROOT"/*/lingo.toml(N)                "$__bro_lingo"/catalog/setting-index.json "$__bro_lingo"/lib/lingo/{complete,highlight,highlight_settings}.py; do
    [[ $input -nt $f ]] && { rebuild=1; break; }
  done
  if (( rebuild )); then
    mkdir -p $d 2>/dev/null && "$__bro_lingo/bin/bro-lingo" gen zsh-hl >| $f.$$ 2>/dev/null && mv -f $f.$$ $f
  fi
  [[ -r $f ]] && source $f
}
__bro_setting_norm() {
  setopt localoptions extendedglob
  REPLY=${(L)1}
  REPLY=${REPLY//[._[:space:]-]##/ }
  REPLY=${${REPLY## }%% }
}
__bro_setting_valid() {
  setopt localoptions no_octal_zeroes
  local verb=$1 area key value pattern alias REPLY
  shift
  (( $# )) || return 0
  [[ $# == 1 && $1 == (-h|--help) ]] && return 0
  # Little Bro and Bruddy are said by name. Their settings are filed under another word.
  if [[ -n ${__bro_setting_name[${(L)1} ${(L)2}]-} ]]; then
    set -- ${=__bro_setting_name[${(L)1} ${(L)2}]} "${@[3,-1]}"
  elif [[ -n ${__bro_setting_name[${(L)1}]-} ]]; then
    set -- ${=__bro_setting_name[${(L)1}]} "${@[2,-1]}"
  fi
  area=${(L)1}
  area=${area//_/-}
  area=${__bro_setting_area[$area]-}
  [[ -n $area ]] || return 2
  shift
  (( $# )) || return 0
  __bro_setting_norm "$*"
  key="$verb $area $REPLY"
  [[ -n ${__bro_setting_key[$key]-} ]] && return 0
  [[ $verb == (set|try) ]] || return 1
  if (( $# == 1 )); then
    key="$verb $area $1"
    [[ -n ${__bro_setting_short[$key]-} ]]
    return
  fi
  value=${@[-1]}
  [[ -n $value ]] || return 1
  __bro_setting_norm "${(j: :)@[1,-2]}"
  key="$verb $area $REPLY"
  key=${__bro_setting_key[$key]-}
  [[ -n $key ]] || return 1
  case ${__bro_setting_kind[$key]} in
    enum|boolean)
      __bro_setting_norm "$value"
      pattern=${__bro_setting_enum[$key]-}
      alias=${__bro_setting_alias[$key]-}
      [[ ( -n $pattern && $REPLY =~ $pattern ) || ( -n $alias && $value =~ $alias ) ]] ;;
    integer|number)
      local -a bounds=(${=__bro_setting_bounds[$key]})
      local number_rx='^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$'
      [[ ${__bro_setting_kind[$key]} == integer ]] && number_rx='^[+-]?[0-9]+$'
      [[ $value =~ $number_rx && ${#value} -lt 64 ]] || return 1
      local -F numerical
      numerical=$(( value ))
      (( (! bounds[2] || numerical >= bounds[1]) && (! bounds[4] || numerical <= bounds[3]) )) ;;
    *) return 0 ;;
  esac
}
__bro_valid() {  # $1 = the words after bro
  setopt localoptions extendedglob
  local -a words=("${(@Q)${(z)1}}") domain_args
  (( ${#words} )) || return 0
  if [[ ${words[1]} == (set|get|reset|try|list) ]]; then
    __bro_setting_valid "${words[@]}"
    local setting_rc=$?
    (( setting_rc == 2 )) || return $setting_rc
  fi
  local cmd_pattern=${__bro_hl_command[${words[1]}]-} tail= domain= domain_key
  domain_args=("${(@)words:#--preview}")
  if (( ${#domain_args} == 4 )); then
    domain_key="${(j: :)domain_args[1,3]}"
    domain=${__bro_hl_domain[$domain_key]-}
    [[ -z $domain || ${domain_args[4]} =~ $domain ]] || return 1
  fi
  if [[ -n $cmd_pattern ]]; then
    (( ${#words} > 1 )) && tail=$'\x1f'"${(pj:\x1f:)words[2,-1]}"
    [[ $tail =~ $cmd_pattern ]] && return 0
  fi
  local line=${(L)1} w out=()
  line=${line//[?!,;:.\"]/ }
  line=${line//(i\'m|im)/i am}
  line=${line//what\'s/what is}
  line=${line//it\'s/it is}
  line=${line//\'/}
  line=${line// hey bro/ hey-bro}
  for w in ${=line}; do (( ${__bro_hl_filler[(Ie)$w]} )) || out+=($w); done
  (( ${#out} )) || return 1
  local pats=${__bro_hl_pat[${out[1]}]}
  [[ -n $pats ]] || return 1
  line="${(j: :)out}"
  [[ $line == ${~pats} ]]
}
__bro_hl() {
  setopt localoptions extendedglob
  region_highlight=(${region_highlight:#*memo=bro*})
  [[ -z ${NO_COLOR+x} ]] || return 0
  [[ $BUFFER == bro || $BUFFER == "bro "* ]] || return 0
  local trimmed=${BUFFER%%[[:space:]]##} n
  n=${#trimmed}
  if [[ $trimmed != $__bro_valid_buffer ]]; then
    __bro_valid_buffer=$trimmed
    __bro_buffer_known=0
    if [[ $trimmed == bro ]] || __bro_valid "${trimmed#bro }"; then
      __bro_buffer_known=1
    fi
  fi
  (( __bro_buffer_known )) || return 0
  local i k=${#__bro_rb} idx color start end
  if (( ! __bro_truecolor || k < 2 )); then
    local -a bands=(13 11 5)
    [[ $TERM == *256color* || ${LINGO_COLOR:-} == 256 ]] && bands=(205 220 135)
    for (( i = 0; i < 3; i++ )); do
      start=$(( i * n / 3 )); end=$(( (i + 1) * n / 3 ))
      region_highlight+=("$start $end fg=${bands[$(( i + 1 ))]},bold memo=bro")
    done
    return 0
  fi
  local spans=${__bro_span_cache[$n]-}
  if [[ -z $spans ]] || (( __bro_phase )); then
    local -a built
    for (( i = 0; i < n; i++ )); do
      idx=$(( i * (k - 1) / (n - 1) + __bro_phase ))
      color=${__bro_rb[$(( idx % k + 1 ))]}
      built+=("$i $(( i + 1 )) fg=$color,bold memo=bro")
    done
    spans=${(F)built}
    (( ! __bro_phase && n < 256 )) && __bro_span_cache[$n]=$spans
  fi
  region_highlight+=("${(@f)spans}")
}
# the shimmer: typing `bro` and a space at full-send rotates the rainbow over it for ~0.2 s. Drawn right here in
# the space key's widget (whatever space did before still runs first): a few `zle -R` frames, and zselect stops
# it the instant another key arrives. No subprocess, no `zle -F` handler, nothing re-entering the redraw hook.
zmodload zsh/zselect 2>/dev/null
typeset -g __bro_space_orig=self-insert
() {
  local -a b=(${(z)"$(bindkey -M main ' ' 2>/dev/null)"})   # (" " magic-space): what space did before
  [[ -n ${b[2]} && ${b[2]} != __bro_space && -n ${widgets[${b[2]}]} ]] && __bro_space_orig=${b[2]}
}
__bro_space() {
  zle $__bro_space_orig
  [[ $BUFFER == "bro " && $LBUFFER == "bro " ]] || return 0
  (( ${+builtins[zselect]} && __bro_truecolor )) || return 0
  [[ ${LINGO_NO_ANIM:-} != 1 && -z ${NO_COLOR+x} ]] || return 0
  [[ -e $__bro_state/bailed ]] && return 0
  [[ -r $__bro_state/send && $(<$__bro_state/send) == full-send ]] || return 0
  local f
  for f in 32 64 96 128 160 192; do
    __bro_phase=$f
    __bro_hl
    zle -R
    zselect -t 3 -r 0 2>/dev/null && break
  done
  __bro_phase=0
  __bro_hl
  zle -R
}
zle -N __bro_space
bindkey -M main ' ' __bro_space
autoload -Uz add-zle-hook-widget add-zsh-hook
add-zle-hook-widget line-pre-redraw __bro_hl
add-zsh-hook precmd __bro_rb_load   # a plain hook, outside zle: the gradient follows `bro term text` / deck changes
# kitty draws its own (coarser) rainbow with a marker in the HyprBro terminal; zsh's is finer, so ask kitty to stand down
[[ -n $KITTY_WINDOW_ID ]] && printf '\e]1337;SetUserVar=lingo_marker=%s\a' "b2Zm"

# ---- the welcome (HyprBro terminal only): terminal art sized to this window, the prompt on the last line
if [[ -n $HYPRBRO_TERM && -z $HYPRBRO_NO_WELCOME ]]; then
  () {
    local cfg=${HYPRBRO_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/hyprbro} pref= p reserve
    [[ -r $cfg/lingo/welcome ]] && pref=$(<$cfg/lingo/welcome)
    [[ $pref == off ]] && return
    p=${(%)PROMPT}; reserve=${#${(f)p}}; (( reserve >= 1 )) || reserve=1
    local f=${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/lingo/welcome/next-${COLUMNS}x${LINES}-$reserve.ans
    # straight to the terminal: p10k's instant prompt captures stdout while .zshrc runs (and would complain)
    if [[ -r $f ]]; then print -rn -- "$(<$f)"$'\n' >$TTY
    else "$__bro_lingo/bin/bro-lingo" welcome --show --cols $COLUMNS --rows $LINES --reserve $reserve >$TTY; fi
    # which drawing is on screen (the light band runs only over that one): the file's mtime, no fork
    local -a m ma; zmodload -F zsh/stat b:zstat 2>/dev/null && zstat -A m +mtime -- $f 2>/dev/null && ma=(--mtime $m[1])
    "$__bro_lingo/bin/bro-lingo" welcome --after $ma --cols $COLUMNS --rows $LINES --reserve $reserve >$TTY 2>/dev/null &!
    typeset -g __bro_welcome_pid=$!
  }
  __bro_welcome_stop() {  # a command is about to print: the light band (fixed rows) stops first
    [[ -n $__bro_welcome_pid ]] && kill $__bro_welcome_pid 2>/dev/null
    unset __bro_welcome_pid
    add-zsh-hook -d preexec __bro_welcome_stop
  }
  autoload -Uz add-zsh-hook && add-zsh-hook preexec __bro_welcome_stop
fi

# ---- "Next up": a sentence a finished command left for this terminal (bro tutorial's next part), typed at the
# next prompt so Enter plays it. Only a fresh one (2 min), only for this tty, only `bro` and plain words.
zmodload zsh/datetime 2>/dev/null
__bro_next_command() {
  local f=${XDG_RUNTIME_DIR:-/tmp/hyprbro-$UID}/hyprbro/lingo/next-command
  [[ -r $f ]] || return 0
  local -a l
  l=("${(@f)$(<$f)}")
  [[ ${l[1]} == $TTY ]] || return 0
  command rm -f -- $f
  (( ${+EPOCHSECONDS} && EPOCHSECONDS - ${l[2]:-0} < 120 )) || return 0
  [[ ${l[3]} =~ "^bro [a-z' ]+\$" ]] && print -z -- "${l[3]}"
  return 0
}
autoload -Uz add-zsh-hook && add-zsh-hook precmd __bro_next_command

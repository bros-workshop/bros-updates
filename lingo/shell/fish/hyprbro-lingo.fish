# HyprBro lingo for fish: prompt segment (deck · level), CTRL+Space move palette, `bro` alone = palette,
# the HyprBro banner. Sourced by the HyprBro terminal (`bro term`, fish -C) and — installed as
# ~/.local/share/fish/vendor_conf.d/hyprbro-lingo.fish — by every fish, where it does NOTHING unless you're in
# the HyprBro terminal or opted in:   set -U hyprbro_lingo_everywhere 1   (undo: set -e -U hyprbro_lingo_everywhere)
# TAB completions are separate (vendor_completions.d/bro.fish) and work in every fish.

status is-interactive; or return
# the cosmetics (rainbow, shimmer, welcome, prompt segment) only in the shell the HyprBro terminal itself started:
# its launch sets __bro_term_shell (not exported, so shells started inside it — tools, agents, subshells — don't
# get it, even though they inherit HYPRBRO_TERM), and only on a real terminal, never over SSH
set -g __bro_cosmetic 0
if set -q __bro_term_shell; and test -t 0; and test -t 1; and not set -q SSH_CONNECTION; and not set -q SSH_TTY
    set __bro_cosmetic 1
end
set -q __bro_lingo_loaded; and return
test $__bro_cosmetic = 1; or set -q hyprbro_lingo_everywhere; or set -q HYPRBRO_ROOT; or return
set -l b (command -s bro)
if not test -n "$b"
    set b "$HYPRBRO_ROOT/bin/bro"
end
set -l root ("$b" --root-path 2>/dev/null); or return
test -d "$root/lingo"; or return
set -gx HYPRBRO_ROOT "$root"
test $__bro_cosmetic = 1; or set -q hyprbro_lingo_everywhere; or return
set -g __bro_lingo_loaded 1
set -g __bro_lingo $HYPRBRO_ROOT/lingo
if set -q HYPRBRO_STATE
    set -g __bro_state $HYPRBRO_STATE
else if set -q XDG_STATE_HOME
    set -g __bro_state $XDG_STATE_HOME/hyprbro
else
    set -g __bro_state $HOME/.local/state/hyprbro
end

# completions, if the install hook hasn't put them on fish's path (fish loads them lazily: look for the file)
set -l __bro_have 0
for d in $fish_complete_path
    test -e $d/bro.fish; and set __bro_have 1; and break
end
test $__bro_have = 1; or $__bro_lingo/bin/bro-lingo gen fish 2>/dev/null | source

# ---- prompt segment: right prompt, in front of any right prompt you already have (plain file reads: no lag)
function __bro_segment --description 'HyprBro: deck · level'
    if test -e $__bro_state/bailed
        set_color -o red; printf '⏻ bailed'; set_color normal
        return
    end
    set -l deck (string trim -- (cat $__bro_state/longboard/current 2>/dev/null))
    set -l lvl (string trim -- (cat $__bro_state/send 2>/dev/null))
    set -l seg
    test -n "$deck"; and set seg "◆ $deck"
    switch "$lvl"
        case full-send
            set seg "$seg ▶ full-send"
        case chill
            set seg "$seg ≈ chill"
        case locked-in
            set seg "$seg ◎ locked-in"
    end
    __bro_grad (string trim -- $seg)
    set_color normal
end

# text along the terminal's gradient (the rainbow file lingo keeps in step with `bro term text`)
function __bro_grad --description 'HyprBro: text in the terminal gradient'
    set -l rb
    # (a missing file must not print: a warning here lands above the first prompt and scrolls the welcome)
    if test -r $__bro_state/lingo/rainbow
        while read -l c
            set -a rb (string replace '#' '' -- $c)
        end <$__bro_state/lingo/rainbow
    end
    if test (count $rb) -lt 2
        set_color magenta; printf '%s' $argv[1]; return
    end
    set -l chars (string split '' -- $argv[1])
    set -l n (count $chars)
    set -l i 0
    for ch in $chars
        set_color (string trim -- $rb[(math "1 + floor($i * ("(count $rb)" - 1) / max($n - 1, 1))")])
        printf '%s' $ch
        set i (math $i + 1)
    end
end
if test $__bro_cosmetic = 1; and functions -q fish_right_prompt; and not functions -q __bro_orig_right_prompt
    functions -c fish_right_prompt __bro_orig_right_prompt
end
if test $__bro_cosmetic = 1
    function fish_right_prompt
        __bro_segment
        if functions -q __bro_orig_right_prompt
            printf ' '
            __bro_orig_right_prompt
        end
        # the prompts are rendered right after this returns: from now on a redraw of the welcome finds one
        set -g __bro_prompt_shown 1
    end
end

# ---- CTRL+Space: the move palette; the pick lands on your command line (Enter runs it)
function __bro_palette_key --description 'HyprBro move palette'
    set -l cur (commandline)
    set -l q ""
    string match -qr '^\s*bro(\s|$)' -- "$cur"; and set q (string replace -r '^\s*bro\s*' '' -- "$cur")
    set -l out ($__bro_lingo/bin/bro-palette --print --query "$q")
    if test $status -eq 0; and test -n "$out"
        commandline -r -- "$out "
    end
    commandline -f repaint
end
if not bind ctrl-space __bro_palette_key 2>/dev/null   # fish 4 key names
    bind \c@ __bro_palette_key                          # fish 3
end
bind -M insert ctrl-space __bro_palette_key 2>/dev/null # vi mode

# ---- `bro` on its own opens the palette
function bro --wraps bro --description 'HyprBro (bro alone: the move palette)'
    if test (count $argv) -eq 0; and isatty stdin; and isatty stdout
        $__bro_lingo/bin/bro-palette
    else
        command bro $argv
    end
end

# ---- Kitty paints the typed line. The abbreviation hook requests one short shimmer at `bro` + space.
if test $__bro_cosmetic = 1; and test "$TERM" = xterm-kitty
    if not set -q NO_COLOR; and not contains -- "$LINGO_COLOR" 16 256
        set -l hint (set_color $fish_color_autosuggestion)
        set -l mode (printf 'gradient%s' "$hint" | base64 -w0)
        printf '\e]1337;SetUserVar=lingo_marker=%s\a' "$mode" >/dev/tty 2>/dev/null
    end
    function __bro_shimmer_abbr
        printf '\e]1337;SetUserVar=lingo_shimmer=MQ==\a' >/dev/tty 2>/dev/null
        echo bro
    end
    abbr --add bro --position command --function __bro_shimmer_abbr 2>/dev/null
end

# ---- the welcome, only in the HyprBro terminal: terminal art sized to this window, the prompt on the last line
# (HYPRBRO_NO_WELCOME: a HyprBro terminal opened for something else, like the tutorial's practice terminal)
if test $__bro_cosmetic = 1; and not set -q HYPRBRO_NO_WELCOME
    set -g __bro_welcome_cache (set -q XDG_CACHE_HOME; and echo $XDG_CACHE_HOME; or echo $HOME/.cache)/hyprbro/lingo/welcome

    # LINGO_WELCOME_TRACE=FILE: one line per welcome write (tests, bug reports)
    function __bro_welcome_trace
        set -q LINGO_WELCOME_TRACE; and printf '%s pid=%s %s\n' (date +%s.%N) $fish_pid "$argv" >>$LINGO_WELCOME_TRACE
    end

    # how many lines the prompt takes — measured WITHOUT side effects. fish_prompt runs in this shell, and
    # prompts keep state in globals: CachyOS's Pure, run once here, believes the session is no longer fresh and
    # prints a blank line above the real first prompt, which scrolled the art up a row under the light band
    # (the "drawn twice, slightly over itself" welcome). Globals the prompt changed are put back, new ones go.
    function __bro_prompt_lines
        set -l __bro_b (set -gL)
        set -l __bro_out (fish_prompt 2>/dev/null)
        set -l __bro_a (set -gL)
        if test "$__bro_b" != "$__bro_a"
            set -l __bro_names (string replace -r ' .*' '' -- $__bro_b)
            for __bro_l in $__bro_a
                contains -- $__bro_l $__bro_b; and continue
                set -l __bro_n (string replace -r ' .*' '' -- $__bro_l)
                if set -l __bro_i (contains -i -- $__bro_n $__bro_names)
                    # `set -gL` quotes each element; a value with a backslash can't be read back: leave it
                    string match -q '*\\\\*' -- $__bro_b[$__bro_i]; and continue
                    eval "set -g $__bro_b[$__bro_i]" 2>/dev/null
                else
                    set -eg $__bro_n
                end
            end
        end
        count $__bro_out
    end

    # the welcome for the window as it is now, from the top-left (the drawing clears the screen and lingo's
    # picture first): pre-drawn for this size (no python before the prompt), else drawn now
    function __bro_welcome_draw
        set -l f $__bro_welcome_cache/next-$COLUMNS"x"$LINES-$__bro_welcome_reserve.ans
        if test -r $f
            __bro_welcome_trace ev=cat why=$argv[1] cols=$COLUMNS rows=$LINES reserve=$__bro_welcome_reserve
            cat $f
        else
            $__bro_lingo/bin/bro-lingo welcome --show --why $argv[1] --cols $COLUMNS --rows $LINES --reserve $__bro_welcome_reserve
        end
        set -g __bro_welcome_drawn "$COLUMNS $LINES"
        # which drawing is on screen: the light band only runs over this one (another terminal of the same size
        # may pre-draw the next piece into the same file meanwhile)
        set -g __bro_welcome_mtime (path mtime $f 2>/dev/null)
    end

    # after the prompt, in the background: full-send's one band of light, then the next piece for this size
    function __bro_welcome_after
        set -l m
        test -n "$__bro_welcome_mtime"; and set m --mtime $__bro_welcome_mtime
        $__bro_lingo/bin/bro-lingo welcome --after $argv $m --shell $fish_pid --cols $COLUMNS --rows $LINES --reserve $__bro_welcome_reserve 2>/dev/null &
        set -g __bro_welcome_pid $last_pid
        disown 2>/dev/null
    end

    function fish_greeting
        set -l cfg (set -q HYPRBRO_CONFIG; and echo $HYPRBRO_CONFIG; or begin; set -q XDG_CONFIG_HOME; and echo $XDG_CONFIG_HOME/hyprbro; or echo $HOME/.config/hyprbro; end)
        set -l pref; test -r $cfg/lingo/welcome; and read pref <$cfg/lingo/welcome
        test "$pref" = off; and return
        # a window that is still opening can report a size it never keeps (tiling, the open animation, a scale
        # change): a degenerate one is waited out, briefly (fish updates COLUMNS/LINES between commands)
        for i in 1 2 3 4 5 6 7 8
            test $COLUMNS -ge 20; and test $LINES -ge 5; and break
            sleep 0.025
        end
        set -g __bro_welcome_reserve (__bro_prompt_lines)
        test "$__bro_welcome_reserve" -ge 1 2>/dev/null; or set -g __bro_welcome_reserve 1
        __bro_welcome_trace ev=greeting cols=$COLUMNS rows=$LINES reserve=$__bro_welcome_reserve
        __bro_welcome_draw greeting
        __bro_welcome_after
    end

    # the window changed size before the first command (it was still opening, tiling, being split): the art on
    # screen is for the old size — kitty reflows it and the light band would draw over it at the old rows. Stop
    # the band, wait for the size to settle, draw once more for the size the window ends at, prompt below it.
    # (fish runs no handler again for a signal that came in while one ran, so the size variables are watched
    # too; anything still missed, the background --after process notices and signals this shell again)
    function __bro_welcome_resize --on-signal WINCH --on-variable COLUMNS --on-variable LINES
        set -q __bro_welcome_drawn; or return
        if set -q __bro_welcome_busy
            set -g __bro_welcome_again 1
            return
        end
        set -g __bro_welcome_busy 1
        set -e __bro_welcome_again
        set -l redrawn 0
        # a size can arrive in steps (width, then height) and while this runs (fish doesn't run a handler
        # again for a signal that came in during it): draw until the art matches the window, at most 3 times
        for attempt in 1 2 3
            for i in 1 2 3 4 5 6
                set -l s "$COLUMNS $LINES"
                sleep 0.03
                test "$s" = "$COLUMNS $LINES"; and break
            end
            test "$__bro_welcome_drawn" = "$COLUMNS $LINES"; and break
            set -q __bro_welcome_pid; and kill $__bro_welcome_pid 2>/dev/null
            set -e __bro_welcome_pid
            __bro_welcome_trace ev=resize from=(string replace ' ' x -- $__bro_welcome_drawn) cols=$COLUMNS rows=$LINES
            # nothing pre-drawn for this size: take the old art away now, not after python has drawn the new one
            test -r $__bro_welcome_cache/next-$COLUMNS"x"$LINES-$__bro_welcome_reserve.ans
            or printf '\e_Ga=d,d=I,i=%d,q=2\e\\\\\e[H\e[2J' 1651666803
            __bro_welcome_draw resize
            set redrawn 1
        end
        set -e __bro_welcome_busy
        if set -q __bro_welcome_again; and test $redrawn = 0
            set -e __bro_welcome_again
            test "$__bro_welcome_drawn" = "$COLUMNS $LINES"; or __bro_welcome_resize
            return
        end
        test $redrawn = 1; or return
        # the cursor is now where the prompt starts. A prompt already on screen is redrawn from the line fish's
        # cursor was on (the last prompt line): go there. Before the first prompt, fish draws it right here.
        set -q __bro_prompt_shown; and string repeat -N -n (math $__bro_welcome_reserve - 1) \n
        commandline -f repaint
        __bro_welcome_after
    end

    # a command is about to print: the light band stops first (it draws at fixed rows), the welcome is history
    function __bro_welcome_stop --on-event fish_preexec
        if set -q __bro_welcome_pid
            kill $__bro_welcome_pid 2>/dev/null
            set -e __bro_welcome_pid
        end
        set -e __bro_welcome_drawn
        functions -e __bro_welcome_stop __bro_welcome_resize
    end
end

# ---- "Next up": a sentence a finished command left for this terminal (bro tutorial's next part), typed at the
# next prompt so Enter plays it. Only a fresh one (2 min), only for this tty, only `bro` and plain words.
if test $__bro_cosmetic = 1
    function __bro_next_command --on-event fish_postexec
        set -l f (set -q XDG_RUNTIME_DIR; and echo $XDG_RUNTIME_DIR; or echo /tmp/hyprbro-(id -u))/hyprbro/lingo/next-command
        test -e $f; or return
        set -l l (cat $f 2>/dev/null)
        test "$l[1]" = (tty 2>/dev/null); or return
        rm -f $f
        test (count $l) -ge 3; or return
        test (math (date +%s) - $l[2]) -lt 120 2>/dev/null; or return
        string match -qr -- "^bro [a-z' ]+\$" $l[3]; or return
        commandline -r -- $l[3]
    end
end

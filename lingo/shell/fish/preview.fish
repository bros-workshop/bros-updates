# The terminal on Studio's Terminal page (lingo/lib/lingo/preview.py), after hyprbro-lingo.fish. One shell stays open.
# The page's process draws each welcome; a key no keyboard has puts it on the screen, as a new window would.
functions -e __bro_welcome_resize __bro_welcome_stop
set -g __bro_preview $__bro_state/lingo/preview
function fish_greeting
    set -g __bro_welcome_reserve (__bro_prompt_lines)
end
function __bro_preview_size --on-event fish_prompt --on-variable COLUMNS --on-variable LINES
    echo (tty) $__bro_welcome_reserve >$__bro_preview.size
end
function __bro_preview_greet
    set -l mode (printf 'gradient%s' (set_color $fish_color_autosuggestion) | base64 -w0)
    # kitty holds the screen until the next key, so that everything changes at once
    printf '\e[?2026h\e]1337;SetUserVar=lingo_marker=b2Zm\a\e]1337;SetUserVar=lingo_marker=%s\a' $mode
    cat $__bro_preview.ans
    string repeat -N -n (math $__bro_welcome_reserve - 1) \n
    commandline -f repaint
end
for mode in default insert
    bind -M $mode \uE777 __bro_preview_greet
    bind -M $mode \uE778 'printf "\e[?2026l"'
    bind -M $mode \uE779 'commandline -r ""'
end

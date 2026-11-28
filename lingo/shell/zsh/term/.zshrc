# HyprBro terminal (bro term): your ~/.zshrc first, then lingo's extras. ZDOTDIR goes back to yours.
ZDOTDIR=${HYPRBRO_ZDOTDIR_ORIG:-$HOME}
unset HYPRBRO_ZDOTDIR_ORIG
[[ -r $ZDOTDIR/.zprofile && -o login ]] && source $ZDOTDIR/.zprofile
[[ -r $ZDOTDIR/.zshrc ]] && source $ZDOTDIR/.zshrc
typeset -g __bro_term_shell=1   # not exported: shells started inside this one don't get the cosmetics
source ${HYPRBRO_ROOT:-${${(%):-%x}:A:h:h:h:h:h}}/lingo/shell/zsh/bro.zsh

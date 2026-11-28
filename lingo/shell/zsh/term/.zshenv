# HyprBro terminal (bro term): zsh starts with ZDOTDIR here; load the user's own startup files first.
ZDOTDIR=${HYPRBRO_ZDOTDIR_ORIG:-$HOME}
[[ -r $ZDOTDIR/.zshenv ]] && source $ZDOTDIR/.zshenv
ZDOTDIR=${${(%):-%x}:A:h}

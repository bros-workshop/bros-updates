# HyprBro terminal (bro term): your ~/.bashrc first, then lingo's extras.
# shellcheck source=/dev/null
[[ -r ~/.bashrc ]] && source ~/.bashrc
__bro_term_shell=1   # not exported: shells started inside this one don't get the cosmetics
source "${HYPRBRO_ROOT:-$(dirname "$(dirname "$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")")")}/lingo/shell/bash/bro.bash"

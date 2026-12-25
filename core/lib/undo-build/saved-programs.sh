# shellcheck shell=bash
# Read through BASH_ENV by each hook of an installer that built_programs.py prepared. The installer clears this
# setting for itself, and a hook copies programs only from a folder it is told about.
case " ${BROS_UNDO_SAVED:-} " in
    *" ${HYPRBRO_COMPONENT:--} "*) export BROS_DESKTOP_CACHE=$BROS_UNDO_PROGRAMS ;;
esac

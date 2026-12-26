# shellcheck shell=bash
# Read through BASH_ENV by each hook of an installer that built_programs.py prepared. The installer clears this
# setting for itself, and a hook copies programs only from a folder it is told about.
case " ${BROS_UNDO_SAVED:-} " in
    *" ${HYPRBRO_COMPONENT:--} "*) export BROS_DESKTOP_CACHE=$BROS_UNDO_PROGRAMS ;;
esac
# 12.4 draws three sets of pointers before it goes on, which takes as long as all its other parts together. At
# sign-in the ones on screen stay, and promotion_login.py runs the noted command once the desktop is ready.
if [[ ${HYPRBRO_COMPONENT:-} == fit && -n ${BROS_POINTERS_LATER:-} ]]; then
    nice() {
        local theme
        if [[ "$*" != *"/cursors/make.py ensure --mode sync "* ]]; then command nice "$@"; return; fi
        printf '%s\0' "$@" >"$BROS_POINTERS_LATER"
        read -r theme _ < <(fit_cursor_target "$HYPRBRO_SEND")
        [[ -f $FIT_ICONS/$theme/manifest.hl ]] || command nice "${@/%sync/target}"
    }
fi

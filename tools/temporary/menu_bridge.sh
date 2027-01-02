# A menu start is exactly pcdisplay_bridge -b. A session started by this
# controller has other arguments and must never trigger another screen share.
menu_bridge() {
    [ "$1" -gt 1 ] || return 1
    [ "$(readlink -f "/proc/$1/exe")" = "$(readlink -f "$bridge")" ] || return 1
    [ "$(tr '\000' ' ' < "/proc/$1/cmdline")" = "$bridge -b " ] || return 1
    tr '\000' '\n' < "/proc/$1/environ" | grep -Fxq 'TG_LAUNCHED_BY=menu'
}

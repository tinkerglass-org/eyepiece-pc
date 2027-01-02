# The PC feeds this script to an authorized ADB shell. No file is installed.
# The menu saves settings.remember by rename, so just masking the file cannot
# keep the write in RAM. Prepare a shadow run tree before making it visible.
menu_main() {
    run=$session_base/run
    log=$session_base/log
    # Keep a reference to the original runtime directory while the UI and
    # bridge use a separate tmpfs. The existing IPC endpoints stay connected.
    cd "$run"
    old_view=/proc/$$/cwd
    work=$run
    ram "$scratch"
    before_run=$(stat -c %d:%i "$run")
    for marker in stop.req restart.req switch.req reload.req power.req display/gui_hide display/popup; do
        [ ! -e "$run/$marker" ] || fail "Tinkerglass occupé : $marker"
    done
    if pidof tinkerglass_settings >/dev/null; then fail "fermer le menu Tinkerglass"; fi
    log_active=0
    run_active=0
    trap menu_cleanup EXIT
    trap 'exit 130' HUP INT TERM
    stage_ram "$log"
    log_active=1
    ram "$log"
    mount -t tmpfs -o size=12m,mode=0771,nosuid,nodev,noexec eyepiece-work "$run"
    run_active=1
    ram "$run"
    [ "$(stat -Lc %d:%i "$old_view")" = "$before_run" ] || fail "vue initiale incohérente"
    for dir in "$old_view"/*; do
        if [ -d "$dir" ] && [ ! -L "$dir" ]; then mkdir -m 0771 "$work/${dir##*/}"; fi
    done
    for name in session health breadcrumb settings.remember ui/palette; do
        if [ -f "$old_view/$name" ] && [ ! -L "$old_view/$name" ]; then
            cp "$old_view/$name" "$work/$name"
        fi
    done
    for name in session.lock hub/hub.sock hub/hub.lock link/link.lock display/ui-sound.sock; do
        if [ -e "$old_view/$name" ]; then ln -s "$old_view/$name" "$work/$name"; fi
    done
    for dir in pcdisplay display menu settings; do ram "$work/$dir"; done
    [ "$(stat -Lc %d:%i "$run/session.lock")" = "$(stat -Lc %d:%i "$old_view/session.lock")" ] || fail "verrou de session"
    echo MENU_READY
    last=
    while read -r -t 15 pulse; do
        [ "$pulse" = poll ] || break
        [ -d "/proc/$ui" ] || break
        [ ! -e /dev/usb-ffs/tgv/ep1 ] || break
        lock=$run/pcdisplay/tinkerglass.lock
        if [ ! -s "$lock" ]; then continue; fi
        pid=
        read -r pid < "$lock" || continue
        case "$pid" in ''|*[!0-9]*) continue;; esac
        [ "$pid" != "$last" ] && [ -r "/proc/$pid/cmdline" ] || continue
        last=$pid
        if menu_bridge "$pid"; then echo "MENU_CLICK $pid"; fi
    done
    exit 0
}
menu_cleanup() {
    rc=$?
    trap - EXIT
    trap '' HUP INT TERM
    if [ "$run_active" = 1 ]; then
        # A normal disconnect releases the lease. Never uncover persistent paths
        # while the bridge or a menu popup is still writing its runtime files.
        while [ -e "$run/display/gui_hidden" ] || [ -e "$run/display/popup" ] ||
              pidof pcdisplay_bridge >/dev/null || pidof tinkerglass_settings >/dev/null; do
            sleep 0.3
        done
        grep -Fq "eyepiece-work $run tmpfs " /proc/mounts || exit 1
        umount "$run" || exit 1
        [ "$(stat -c %d:%i "$run")" = "$before_run" ] || exit 1
        echo "Restauré : $run" >&2
    fi
    if [ "$log_active" = 1 ]; then release_ram "$log" || exit 1; fi
    cd /
    rmdir "$scratch"
    exit "$rc"
}
menu_main

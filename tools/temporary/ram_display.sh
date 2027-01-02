# Used only for the existing, temporary Tinkerglass session.
session_base=/data/tinkerglass
for tool in timeout mount umount readlink stat mktemp pidof grep; do
    command -v "$tool" >/dev/null || fail "outil manquant : $tool"
done
ram /tmp
ui=$(pidof dji_glasses) || fail "interface DJI absente"
case "$ui" in ''|*[!0-9]*) fail "interface DJI ambiguë";; esac
ns=$(readlink /proc/self/ns/mnt)
[ -n "$ns" ] && [ "$(readlink "/proc/$ui/ns/mnt")" = "$ns" ] || fail "montages distincts"
[ "$(stat -c %u "/proc/$ui")" = 0 ] || fail "interface incompatible"
if pidof pcdisplay_bridge >/dev/null; then fail "pont déjà actif"; fi
for dir in "$session_base" "$session_base/run" "$session_base/run/display" "$session_base/log"; do
    [ "$(readlink -f "$dir")" = "$dir" ] || fail "chemin inattendu"
    if grep -Fq " $dir " /proc/mounts; then fail "montage déjà en place : $dir"; fi
done
if [ -e "$session_base/run/display/overlay.lock" ]; then
    inode=$(stat -c %i "$session_base/run/display/overlay.lock")
    if grep -q ":$inode " /proc/locks; then fail "superposition active"; fi
fi
before_display=$(stat -c %d:%i "$session_base/run/display")
before_log=$(stat -c %d:%i "$session_base/log")
stage_ram() {
    mount -t tmpfs -o size=2m,mode=0771,nosuid,nodev,noexec "eyepiece-${1##*/}" "$1"
}
release_ram() {
    dir=$1
    case "$dir" in
      "$session_base/log") old=$before_log ;;
      "$session_base/run/display") old=$before_display ;;
      *) return 1 ;;
    esac
    grep -Fq "eyepiece-${dir##*/} $dir tmpfs " /proc/mounts || return 1
    n=0
    until umount "$dir"; do
        n=$((n+1))
        [ "$n" -lt 6 ] || return 1
        sleep 0.1
    done
    [ "$(stat -c %d:%i "$dir")" = "$old" ] || return 1
    echo "Restauré : $dir" >&2
}
scratch=$(mktemp -d /tmp/eyepiece.XXXXXX) || fail "espace temporaire"
trap 'rmdir "$scratch"' EXIT

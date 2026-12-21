export TG_RUN_ROOT=/data/tinkerglass/run
export TG_RUN_DIR=$TG_RUN_ROOT/pcdisplay
for dir in "$TG_RUN_ROOT" "$TG_RUN_DIR" "$TG_RUN_ROOT/display" /data/tinkerglass/log; do
    ram "$dir"
done
grep -Fq 'eyepiece-work /data/tinkerglass/run tmpfs ' /proc/mounts || fail 'session RAM absente'
grep -Fq 'eyepiece-log /data/tinkerglass/log tmpfs ' /proc/mounts || fail 'journal RAM absent'
menu_bridge "$requested" || fail 'menu déjà fermé'
[ "$(cat "$TG_RUN_DIR/tinkerglass.lock")" = "$requested" ] || fail 'session changée'
# The bridge implements its own handoff from the menu instance using its lock.
exec timeout -k 2 3600 "$bridge" -b -H -l - -p 0

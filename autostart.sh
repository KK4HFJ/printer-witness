#!/bin/bash
# Makes the witness checker start by itself after a reboot, and come back if it stops. Needs systemd.
#
#   sudo ./autostart.sh witness /path/to/printer-witness    the folder with check.py and .env
#   sudo ./autostart.sh remove  witness                     undo: no more automatic start
#
# It runs the checker as the owner of its folder, never as root, and only lets it write inside that folder.
# It never touches OctoPrint or the printer, and it refuses to run unless the printer is idle.
set -euo pipefail

die() { echo "STOPPED: $*" >&2; exit 1; }
[ $# -eq 2 ] || { sed -n '2,8p' "$0"; exit 2; }
[ "$(id -u)" = 0 ] || die "run it with sudo"
UNITS=${UNITS:-/etc/systemd/system}

if [ "$1" = remove ]; then
  [ "$2" = witness ] || die "the only thing to remove is: witness"
  systemctl disable --now "$2.service"
  rm -f "$UNITS/$2.service"; systemctl daemon-reload
  echo "$2 no longer starts by itself, and is stopped now"; exit 0
fi

WHAT=$1; DIR=$(readlink -f "$2")
case $DIR in *[[:space:]%\"\\]*) die "the folder's path has a space or a special character in it";; esac
OWNER=$(stat -c %U "$DIR"); [ "$OWNER" != root ] || die "$DIR belongs to root; it should belong to your own user"
[ -f "$DIR/.env" ] || die "no .env in $DIR"
PY=$DIR/.venv/bin/python
[ -x "$PY" ] || PY=$(command -v python3)
as_owner() { runuser -u "$OWNER" -- "$@"; }

case $WHAT in
witness)
  [ -f "$DIR/check.py" ] || die "no check.py in $DIR"
  [ -f "$DIR/limits.json" ] || die "no limits.json in $DIR: run check.py learn first, so it knows your printer"
  as_owner "$PY" -c 'import paho.mqtt.client' || die "$PY has no paho-mqtt. Which Python does the running copy use?"
  row=$(tail -n 1 "$DIR/history.csv"); state=$(echo "$row" | cut -d, -f2); age=$(( $(date +%s) - $(stat -c %Y "$DIR/history.csv") ))
  # a fresh row must say idle; if the checker is down there is no fresh row, and a person has to say so
  if [ "$age" -gt 60 ]; then [ "${PRINTER_IS_IDLE:-}" = yes ] || die "the last reading is ${age} s old, so I can't tell whether it's printing. If the printer is idle, run it again with PRINTER_IS_IDLE=yes"
  elif [ "$state" != idle ]; then die "the printer is '$state'. Wait until it's idle"; fi
  about="Witness checker: compares the printer with OctoPrint (watch-only)"; run="$PY -u check.py"; match='check\.py$' ;;
*) die "the first word should be witness or remove" ;;
esac
chmod 600 "$DIR/.env"; chown "$OWNER": "$DIR/.env"

# Copies started by hand from this same folder. Only those: matched by command AND folder, stopped by number.
copies() {
  for p in $(pgrep -f -- "$match" || true); do
    if [ "$(readlink "/proc/$p/cwd" 2>/dev/null)" = "$DIR" ] || tr '\0' '\n' < "/proc/$p/cmdline" 2>/dev/null | grep -qxF "$DIR/check.py"; then echo "$p"; fi
  done; true; }

cat > "$UNITS/$WHAT.service" <<EOF
[Unit]
Description=$about
Wants=network-online.target
After=network-online.target docker.service
StartLimitIntervalSec=0

[Service]
User=$OWNER
WorkingDirectory=$DIR
ExecStart=$run
Environment=PYTHONUNBUFFERED=1
Restart=always
RestartSec=10
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=$DIR

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl stop "$WHAT.service" 2>/dev/null || true
old=$(copies)
if [ -n "$old" ]; then
  echo "stopping the copy started by hand: $(echo $old)"; kill -TERM $old
  for _ in $(seq 20); do [ -z "$(copies)" ] && break; sleep 0.5; done
  [ -z "$(copies)" ] || die "it didn't stop. Nothing was started, so there is still only one copy"
fi
systemctl enable --now "$WHAT.service"
sleep "${SETTLE:-15}"
n=$(copies | wc -l)
systemctl is-active --quiet "$WHAT.service" || { journalctl -u "$WHAT" -n 20 --no-pager; die "$WHAT isn't running; see above"; }
[ "$n" = 1 ] || die "$n copies are running, expected 1"
echo "OK: $WHAT is running as $OWNER, 1 copy, starts at boot: $(systemctl is-enabled "$WHAT.service")"
echo "Its messages: journalctl -u $WHAT -n 20 --no-pager"

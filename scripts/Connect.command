#!/bin/zsh
# Run from Finder on the Mac after approval and production provisioning.
set -eu
cd -- "${0:A:h:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export HEALTH_TIMEZONE="${HEALTH_TIMEZONE:-Asia/Kolkata}" HEALTH_DATA_DIR="$PWD/personal-data"
py="$PWD/.venv/bin/python"
if [[ ! -x "$py" || ! -s "$HEALTH_DATA_DIR/state/portal-pairing.txt" || ! -s "$HEALTH_DATA_DIR/state/portal-publisher" ]]; then
  print "Missing local installation or pairing files. Keep the existing keys and check the project folder."
  exit 1
fi
print "Checking the encrypted relay and private backup…"
if ! "$py" -m health_observatory relay; then
  print "Connection check failed. Check Internet access and your personal GitHub CLI login. No schedule changes made."
  exit 1
fi
"$py" -m health_observatory scheduler install sync portal
for service in sync portal; do
  /bin/launchctl print "gui/$(/usr/bin/id -u)/local.health-observatory.$service" >/dev/null
done
print "Enabled Garmin every 30 minutes and the phone relay every 15 minutes while logged in and awake."
print "Opening the dashboard and your private code. Save the code in your password manager, then close the text file."
origin=$("$py" -m health_observatory.relay origin)
/usr/bin/open "$origin"
/usr/bin/open -a TextEdit "$HEALTH_DATA_DIR/state/portal-pairing.txt"

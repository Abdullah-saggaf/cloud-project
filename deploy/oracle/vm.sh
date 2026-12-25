#!/usr/bin/env bash
# Sets up a virtual machine from Cloud Shell, or runs one of the app's commands on it.
#   bash deploy/oracle/vm.sh IP_ADDRESS setup
#   bash deploy/oracle/vm.sh IP_ADDRESS check            (tests the database, sign-in and storage)
#   bash deploy/oracle/vm.sh IP_ADDRESS init-db          (or: seed, ai train, ai check,
#                                                         verify-provider EMAIL)
# "setup" needs the app's settings in ~/mediconnect.env. settings.py writes that file.
set -euo pipefail
folder="$(dirname "$0")"

address="${1:?Give the public IP address of the virtual machine}"
shift
[ $# -gt 0 ] || { echo "Say what to do, such as: setup" >&2; exit 1; }
machine="opc@$address"
options=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o ServerAliveInterval=30)

if [ "$1" = setup ]; then
  settings="$HOME/mediconnect.env"
  [ -f "$settings" ] || { echo "Make the settings first: python3 deploy/oracle/settings.py" >&2; exit 1; }
  if grep -nE 'CHANGE_ME|^[A-Z_]+=(["'\'' ]|$)' "$settings"; then
    echo "These settings are missing. Run: python3 deploy/oracle/settings.py" >&2
    exit 1
  fi
  # The settings hold passwords, so only the administrator of the machine can read them.
  ssh "${options[@]}" "$machine" 'sudo install -m 600 /dev/stdin /etc/mediconnect.env' < "$settings"
  ssh "${options[@]}" "$machine" 'sudo bash -s' < "$folder/vm/setup.sh"
elif [ "$1" = check ]; then
  ssh "${options[@]}" "$machine" 'sudo podman exec -i --env PYTHONPATH=. mediconnect python -' < "$folder/vm/check.py"
else
  # The sample accounts get a random password, because people sign in through Oracle instead.
  ssh "${options[@]}" "$machine" \
    "sudo podman exec --env SEED_PASSWORD=$(openssl rand -hex 24) mediconnect flask --app app $(printf '%q ' "$@")"
fi

#!/usr/bin/env bash
# Runs on the virtual machine (Oracle Linux 9), started by vm.sh. Safe to run again.
set -euo pipefail

settings=/etc/mediconnect.env
source_url="https://github.com/Abdullah-saggaf/cloud-project.git"
# OWASP ModSecurity Core Rule Set on nginx, fixed to the version that was tested.
waf_image="docker.io/owasp/modsecurity-crs@sha256:1975f5078f8758c757e9bd5ec246a53f1583eb6199bc9f8da4003a354239abdc"

main() {
# The small AMD machine has 1 GB of memory, too little to install and build without swap.
if [ "$(awk '/MemTotal/ {print $2}' /proc/meminfo)" -lt 3000000 ] && [ ! -f /swap-mediconnect ]; then
  dd if=/dev/zero of=/swap-mediconnect bs=1M count=3072 status=none
  chmod 600 /swap-mediconnect
  mkswap /swap-mediconnect >/dev/null
  echo "/swap-mediconnect none swap defaults 0 0" >> /etc/fstab
  swapon /swap-mediconnect
fi

command -v podman >/dev/null && command -v git >/dev/null || dnf install -y podman git

rm -rf /opt/mediconnect
git clone --quiet --depth 1 "$source_url" /opt/mediconnect
podman build --tag mediconnect /opt/mediconnect

start() {  # name, then what "podman run" needs
  podman rm --force --ignore "$1" >/dev/null
  podman run --detach --name "$1" --network host --restart always "${@:2}" >/dev/null
}
start mediconnect --env-file "$settings" localhost/mediconnect
start waf \
  --volume /opt/mediconnect/deploy/oracle/vm/waf.conf.template:/etc/nginx/templates/conf.d/default.conf.template:ro,Z \
  --volume /opt/mediconnect/deploy/oracle/vm/waf-exceptions.conf.template:/etc/nginx/templates/modsecurity.d/modsecurity-override.conf.template:ro,Z \
  "$waf_image"
systemctl enable --now podman-restart.service  # starts both again after a reboot

# The machine's own firewall: only the web firewall's port is open to the network.
if systemctl is-active --quiet firewalld; then
  firewall-cmd --quiet --permanent --add-port=8080/tcp
  firewall-cmd --quiet --reload
fi

for _ in $(seq 30); do
  if curl -fsS -o /dev/null http://127.0.0.1:8080/healthz 2>/dev/null; then
    echo "Ready: the app answers through the web firewall on port 8080."
    exit 0
  fi
  sleep 2
done
echo "The app does not answer yet. Its last messages:" >&2
podman logs --tail 20 mediconnect >&2
exit 1
}

# This script arrives through standard input, so nothing inside it may read from there.
main </dev/null

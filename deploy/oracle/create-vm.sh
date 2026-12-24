#!/usr/bin/env bash
# Creates one virtual machine from Cloud Shell. When Oracle has no room, it tries again
# once a minute, up to 40 times. It stops at the first success or at any other problem.
#   bash deploy/oracle/create-vm.sh check                   what the region has room for; creates nothing
#   bash deploy/oracle/create-vm.sh mediconnect-1 free      Ampere A1, 1 OCPU and 6 GB, Always Free for two
#   bash deploy/oracle/create-vm.sh mediconnect-1 credit    AMD E5, 1 OCPU and 6 GB, uses trial credit
# It uses the compartment "mediconnect", the subnet "app" and the security group "nsg-app".
set -euo pipefail

tries="${TRIES:-40}"
pause="${PAUSE:-60}"
name="${1:?Give a name and a kind, such as: mediconnect-1 free}"
root="${OCI_TENANCY:?Run this in Cloud Shell, which sets OCI_TENANCY}"

stop() { echo "$*" >&2; exit 1; }
first() { oci "$@" --raw-output 2>/dev/null || true; }  # prints nothing when there is no match

domain="$(first iam availability-domain list --query 'data[0].name')"
[ -n "$domain" ] || stop "Oracle did not answer. Restart Cloud Shell and try again."

if [ "$name" = check ]; then
  oci compute compute-capacity-report create -c "$root" --availability-domain "$domain" \
    --shape-availabilities '[
      {"instanceShape": "VM.Standard.A1.Flex", "instanceShapeConfig": {"ocpus": 1, "memoryInGBs": 6}},
      {"instanceShape": "VM.Standard.E2.1.Micro"},
      {"instanceShape": "VM.Standard.E5.Flex", "instanceShapeConfig": {"ocpus": 1, "memoryInGBs": 6}}]' \
    --query 'data."shape-availabilities"[].{shape: "instance-shape", status: "availability-status"}' \
    --output table
  exit
fi

[[ "$name" =~ ^mediconnect-[1-4]$ ]] || stop "The name must be mediconnect-1, -2, -3 or -4."
case "${2:-}" in
  free)   shape=VM.Standard.A1.Flex ;;
  credit) shape=VM.Standard.E5.Flex ;;
  *)      stop "Choose free or credit." ;;
esac

key="$HOME/.ssh/id_rsa.pub"
[ -f "$key" ] || stop "There is no key in $key. Run: ssh-keygen -t rsa -b 3072 -N '' -f ~/.ssh/id_rsa"
compartment="$(first iam compartment list -c "$root" --name mediconnect --lifecycle-state ACTIVE --query 'data[0].id')"
[ -n "$compartment" ] || stop "The compartment mediconnect was not found."
subnet="$(first network subnet list -c "$compartment" --display-name app --query 'data[0].id')"
[ -n "$subnet" ] || stop "The subnet app was not found."
group="$(first network nsg list -c "$compartment" --display-name nsg-app --query 'data[0].id')"
[ -n "$group" ] || stop "The network security group nsg-app was not found."
image="$(first compute image list -c "$root" --shape "$shape" --operating-system "Oracle Linux" \
  --operating-system-version 9 --lifecycle-state AVAILABLE --sort-by TIMECREATED --sort-order DESC \
  --query "data[?!contains(\"display-name\", 'Minimal')] | [0].id")"
[ -n "$image" ] || stop "Oracle offers no Oracle Linux 9 image for $shape in this region."

# The OCID of a machine with this name that has not been deleted.
existing() {
  oci compute instance list -c "$compartment" --display-name "$name" --all --raw-output \
    --query "data[?\"lifecycle-state\" != 'TERMINATED' && \"lifecycle-state\" != 'TERMINATING'] | [0].id" 2>/dev/null
}

# Counts free machines, so that a third one cannot use up credit. A failed count also stops here.
free_machines() {
  oci compute instance list -c "$compartment" --all --query "length(data[?shape == 'VM.Standard.A1.Flex' &&
    \"lifecycle-state\" != 'TERMINATED' && \"lifecycle-state\" != 'TERMINATING'])" 2>/dev/null
}

machine="$(existing)" || stop "Could not read the list of machines. Try again."
[ -z "$machine" ] || stop "$name already exists, so nothing was created."
if [ "$shape" = VM.Standard.A1.Flex ]; then
  count="$(free_machines)" || stop "Could not read the list of machines. Try again."
  [ "${count:-0}" -lt 2 ] || stop "There are already two free machines, which is the free allowance."
fi

for ((try = 1; try <= tries; try++)); do
  if answer="$(oci --no-retry compute instance launch -c "$compartment" --availability-domain "$domain" \
      --display-name "$name" --shape "$shape" --shape-config '{"ocpus": 1, "memoryInGBs": 6}' \
      --image-id "$image" --subnet-id "$subnet" \
      --nsg-ids "[\"$group\"]" --assign-public-ip true --ssh-authorized-keys-file "$key" \
      --query data.id --raw-output 2>&1)"; then
    break
  fi
  case "$answer" in
    *"Out of host capacity"* | *"Out of capacity"*) reason="no room for $shape" ;;
    *TooManyRequests*)                             reason="Oracle asks to slow down" ;;
    *) printf '%s\n' "$answer" >&2; stop "Stopped, because this is not a lack of room." ;;
  esac
  echo "$(date +%H:%M) try $try of $tries: $reason"
  [ "$try" -lt "$tries" ] || stop "Nothing was created. Try again later."
  sleep "$pause"
  # An answer can get lost on the way, so look before asking for the same machine again.
  machine="$(existing)" || stop "Could not check whether $name exists. Look in the console first."
  [ -z "$machine" ] || break
done

echo "$name was created. Waiting for its address."
for _ in $(seq 30); do
  machine="${machine:-$(existing || true)}"
  if [ -n "$machine" ]; then
    address="$(first compute instance list-vnics --instance-id "$machine" --query 'data[0]."public-ip"')"
    [ -z "$address" ] || { echo "$name  $shape  public IP address: $address"; exit; }
  fi
  sleep 5
done
echo "It has no address yet. Look at it in the console, under Compute, Instances."

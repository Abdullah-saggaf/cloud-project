#!/usr/bin/env bash
# Builds the app's image and uploads it to Oracle's Container Registry.
# Run in Cloud Shell, from the project's folder:  bash deploy/oracle/build-image.sh [TAG]
set -euo pipefail
cd "$(dirname "$0")/../.."

tag="${1:-v1}"
region="${OCI_REGION:?Run this in Cloud Shell, which sets OCI_REGION}"
namespace="$(oci os ns get --query data --raw-output)"
registry="ocir.${region}.oci.oraclecloud.com"
image="${registry}/${namespace}/mediconnect:${tag}"

echo "Sign in to the registry. The password is your auth token, not your Oracle password."
read -rp "Your Oracle user name, as shown in your profile: " user
podman login "$registry" --username "${namespace}/${user}"

podman build --tag "$image" .
podman push "$image"

# An image runs only on the kind of processor it was built on.
case "$(uname -m)" in
  aarch64) shape="CI.Standard.A1.Flex (Ampere)" ;;
  *)       shape="CI.Standard.E4.Flex (AMD)" ;;
esac
echo
echo "Uploaded: $image"
echo "Choose this shape for the container instance: $shape"

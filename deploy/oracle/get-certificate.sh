#!/usr/bin/env bash
# Gets a free HTTPS certificate from Let's Encrypt for a DuckDNS address.
# Run in Cloud Shell with its public network turned on:
#   bash deploy/oracle/get-certificate.sh NAME.duckdns.org
# The certificate lasts 90 days. The private key stays in ~/certificates, so never commit that folder.
set -euo pipefail

domain="${1:?Give your address, such as NAME.duckdns.org}"
folder="$HOME/certificates"
version="5.10.3"  # lego, a program that asks Let's Encrypt for certificates

case "$(uname -m)" in
  aarch64) cpu=arm64; checksum=0332bfe7917da3799c1d0e0cba9e4720bdcb757cd7bd2d25495580079be42999 ;;
  *)       cpu=amd64; checksum=7cc659e72831edb002a772269b8c23eddb258f620ab2b3406bda52ea3223aa24 ;;
esac

umask 077  # only you can read the files made below
mkdir -p "$folder"
cd "$folder"
curl -fsSL -o lego.tar.gz \
  "https://github.com/go-acme/lego/releases/download/v${version}/lego_v${version}_linux_${cpu}.tar.gz"
echo "${checksum}  lego.tar.gz" | sha256sum --check --quiet
tar -xzf lego.tar.gz lego

read -rsp "Your DuckDNS token (it stays hidden): " DUCKDNS_TOKEN
echo
export DUCKDNS_TOKEN
./lego run --accept-tos --path "$folder" --domains "$domain" --dns duckdns --key-type RSA2048

echo
echo "For the load balancer:"
echo "  SSL certificate: $folder/certificates/${domain}.crt"
echo "  Private key:     $folder/certificates/${domain}.key"

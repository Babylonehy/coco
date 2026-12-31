#!/bin/bash
# Explicit one-time setup. Never call this from package or update scripts.
set +x
set -euo pipefail
keychain="$HOME/Library/Keychains/Coco-Fixed-Signing.keychain-db"
name="Coco Fixed Build Signing"
if [[ ! -e "$keychain" ]]; then
  setup_dir=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/coco-enroll.XXXXXXXX")
  trap '/bin/rm -f "$setup_dir/create-fixed-keychain" && /bin/rmdir "$setup_dir"' EXIT
  /usr/bin/clang -fobjc-arc -Wno-deprecated-declarations -framework Foundation -framework Security \
    -o "$setup_dir/create-fixed-keychain" "$(dirname "$0")/create-fixed-keychain.m"
  "$setup_dir/create-fixed-keychain"
fi
/usr/bin/security show-keychain-info "$keychain" >/dev/null
existing=$(/usr/bin/security find-certificate -a -c "$name" -Z "$keychain")
if [[ -n "$existing" ]]; then
  echo 'Signing certificate already exists. Refusing to rotate keys.' >&2
  exit 1
fi

# Pass the new identity directly between Apple tools. No private key file,
# passwords, global trust settings or blanket keychain access.
unset identity
identity=$(printf '[req]\ndistinguished_name=dn\n[dn]\ncommonName=Local\n' |
  /usr/bin/openssl req -config /dev/stdin -newkey rsa:3072 -nodes -sha256 -x509 \
    -days 3650 -subj "/CN=$name" -addext 'basicConstraints=critical,CA:FALSE' \
    -addext 'keyUsage=critical,digitalSignature' -addext 'extendedKeyUsage=critical,codeSigning' \
    -keyout /dev/stdout -out /dev/stdout)
printf '%s\n' "$identity" |
  /usr/bin/security import /dev/stdin -k "$keychain" -t agg -f pemseq -x -T /usr/bin/codesign
unset identity

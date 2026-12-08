#!/bin/sh
set -eu
umask 077

helper='__HOST_HELPER__'
version='__HOST_HELPER_VERSION__'
public_key='__HOST_HELPER_PUBLIC_KEY_BASE64__'
servitor_tag='__SERVITOR_TAG__'
servitor_bootstrap_sha='__SERVITOR_BOOTSTRAP_SHA256__'
repository="psewdon1m-exocortex/$helper"
base="https://github.com/$repository/releases/download/$helper-v$version"
fail() { printf '%s\n' "$helper bootstrap: $*" >&2; exit 1; }
download() {
  python3 - "$@" <<'GRYPHON_RELEASE_DOWNLOAD'
__RELEASE_DOWNLOAD_SOURCE__
GRYPHON_RELEASE_DOWNLOAD
}
[ "$(id -u)" -eq 0 ] || fail 'run as root'
for command in curl openssl python3 sha256sum; do command -v "$command" >/dev/null 2>&1 || fail "$command is required"; done
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT HUP INT TERM
printf '%s' "$public_key" | openssl base64 -d -A >"$work/$helper.pem" || fail 'embedded release key is invalid'
manifest="$helper-linux-release-linux-x64.json"
download "https://api.github.com/repos/$repository/releases/tags/$helper-v$version" "$work/published.json" 1048576 60
download "$base/$manifest" "$work/$manifest" 2097152 90
download "$base/$manifest.sig.json" "$work/$manifest.sig.json" 16384 90
artifact=$(python3 - "$work" "$helper" "$version" <<'PY'
import base64, hashlib, json, pathlib, re, subprocess, sys
root, helper, version = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
name = helper + '-linux-release-linux-x64.json'
published = json.loads((root/'published.json').read_bytes())
assert published.get('tag_name') == helper + '-v' + version and published.get('draft') is False and published.get('prerelease') is False
body = root/name
envelope = json.loads((root/(name+'.sig.json')).read_bytes())
manifest = json.loads(body.read_bytes())
key = root/(helper+'.pem')
assert envelope.get('schema') == 'exocortex.release-signature.v1' and envelope.get('algorithm') == 'RSA-PSS-SHA256'
der = subprocess.check_output(['openssl','pkey','-pubin','-in',str(key),'-outform','DER'])
assert hashlib.sha256(der).hexdigest() == envelope.get('key_id')
details = subprocess.check_output(['openssl','pkey','-pubin','-in',str(key),'-text','-noout'], text=True)
assert re.search(r'Public-Key: \((?:3072|4096|6144|8192) bit\)', details)
signature = root/'signature'; signature.write_bytes(base64.b64decode(envelope['signature'], validate=True))
subprocess.run(['openssl','dgst','-sha256','-verify',str(key),'-signature',str(signature),'-sigopt','rsa_padding_mode:pss',
                '-sigopt','rsa_pss_saltlen:32',str(body)], check=True, stdout=subprocess.DEVNULL)
assert manifest.get('schema') == 'exocortex.' + helper + '.release.v1' and manifest.get('product') == helper + '-linux'
assert manifest.get('version') == version and manifest.get('runtime') == 'linux-x64'
assert re.fullmatch(r'[A-Za-z0-9_.-]+\.tar\.gz', manifest.get('artifact',''))
assert re.fullmatch(r'[a-f0-9]{64}', manifest.get('sha256',''))
print(manifest['artifact'])
PY
) || fail 'signed helper release is invalid'
download "$base/$artifact" "$work/$artifact" 268435456 300
expected=$(python3 - "$work/$manifest" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))['sha256'])
PY
)
printf '%s  %s\n' "$expected" "$work/$artifact" | sha256sum -c - >/dev/null || fail 'helper archive digest mismatch'
select_servitor_cli() {
  for cli in servitor updater; do
    if command -v "$cli" >/dev/null 2>&1 && "$cli" host capabilities >/dev/null 2>&1; then
      printf '%s\n' "$cli"
      return 0
    fi
  done
  return 1
}
if ! servitor_cli=$(select_servitor_cli); then
  servitor_base="https://github.com/psewdon1m-exocortex/servitor/releases/download/$servitor_tag"
  download "$servitor_base/bootstrap.sh" "$work/servitor-bootstrap.sh" 1048576 120
  printf '%s  %s\n' "$servitor_bootstrap_sha" "$work/servitor-bootstrap.sh" | sha256sum -c - >/dev/null || fail 'pinned Servitor bootstrap digest mismatch'
  sh "$work/servitor-bootstrap.sh"
  servitor_cli=$(select_servitor_cli) || fail 'Servitor host-dependency protocol is unavailable; update Servitor first'
fi
"$servitor_cli" "$helper" install --bundle "$work"
"$servitor_cli" host seed-source "$helper" "https://github.com/$repository"
printf '%s\n' "$helper is installed."
if [ "$helper" = gryphon ]; then
  printf '%s\n' \
    'Host configuration is in /etc/gryphon/gryphon.env.' \
    'Set GRYPHON_PUBLIC_ORIGIN to the public HTTPS origin, or configure GRYPHON_KERNEL_URL and GRYPHON_KERNEL_TOKEN_FILE for Kernel discovery.' \
    "Open the Servitor TUI with sudo $servitor_cli tui to register and pair the Telegram adapter." \
    'Validate the running instance with sudo gryphon status.'
else
  printf '%s\n' "Configure external integrations in the Servitor TUI with sudo $servitor_cli tui."
fi

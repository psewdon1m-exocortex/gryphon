"""Check anonymous candidate bytes and trusted archives before promotion."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import urllib.error


def asset_names():
    return {'bootstrap.sh', 'gryphon.pem', *(name for r in ('linux-x64', 'linux-arm64')
        for name in (f'gryphon-linux-{r}.tar.gz', f'gryphon-linux-release-{r}.json',
                     f'gryphon-linux-release-{r}.json.sig.json'))}


def validate_archive(filename, version, runtime):
    seen, total = {}, 0
    with tarfile.open(filename, 'r:gz') as archive:
        for m in archive:
            p = PurePosixPath(m.name)
            if p.as_posix() == '.' and m.isdir(): continue
            total += m.size
            if (p.is_absolute() or '..' in p.parts or '\\' in m.name or p.as_posix() in seen
                    or not (m.isfile() or m.isdir()) or len(seen) >= 4096
                    or m.size > 256 * 1024**2 or total > 512 * 1024**2):
                raise ValueError('Unsafe archive member: ' + m.name)
            seen[p.as_posix()] = m
        required = ['package.json', 'dist/main.js', 'dist/cli.js', 'runtime/node',
                    'packaging/linux/install.sh', 'packaging/linux/gryphon.service',
                    'packaging/linux/gryphonctl']
        if any(n not in seen or not seen[n].isfile() for n in required):
            raise ValueError('Required runtime files missing')
        if seen['package.json'].size > 65536: raise ValueError('Oversized package metadata')
        package = json.loads(archive.extractfile(seen['package.json']).read())
        if (package.get('name') != '@exocortex/gryphon' or package.get('version') != version
                or package.get('hostDependencyProtocol') != 1):
            raise ValueError('Package identity or host protocol mismatch')
        elf = archive.extractfile(seen['runtime/node']).read(20)
        if (len(elf) != 20 or elf[:6] != b'\x7fELF\x02\x01'
                or struct.unpack('<H', elf[18:20])[0] != {'linux-x64': 62, 'linux-arm64': 183}[runtime]
                or not seen['runtime/node'].mode & 0o111):
            raise ValueError('Node architecture or executable mode mismatch')
    return len(seen)


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith('https://'): raise ValueError('Non-HTTPS redirect refused')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, target, maximum):
    if not url.startswith('https://'): raise ValueError('HTTPS required')
    request = urllib.request.Request(url, headers={'User-Agent': 'gryphon-anonymous-verifier',
                                                  'Cache-Control': 'no-cache'})
    h, size = hashlib.sha256(), 0
    with urllib.request.build_opener(HTTPSRedirect).open(request, timeout=120) as r, target.open('xb') as f:
        if r.status != 200: raise ValueError('Anonymous download rejected')
        while block := r.read(1024**2):
            size += len(block)
            if size > maximum: raise ValueError('Download exceeds limit')
            h.update(block);f.write(block)
    return size, h.hexdigest()


def api(repo, route):
    with tempfile.TemporaryDirectory() as temp:
        p = Path(temp) / 'response.json'
        download('https://api.github.com/repos/' + repo + route + '?observed=' + str(time.time_ns()), p, 2 * 1024**2)
        return json.loads(p.read_bytes())


def verify_metadata(repo, version, revision, directory, stable):
    tag = 'gryphon-v' + version
    release = api(repo, '/releases/tags/' + tag)
    if release['draft'] or release['prerelease'] == stable or release['tag_name'] != tag:
        raise ValueError('Release visibility/state mismatch')
    ref = api(repo, '/git/ref/tags/' + tag)['object']
    for _ in range(4):
        if ref['type'] != 'tag': break
        ref = api(repo, '/git/tags/' + ref['sha'])['object']
    if ref['type'] != 'commit' or ref['sha'] != revision: raise ValueError('Tag/source mismatch')
    assets = {a['name']: a for a in release['assets']}
    if len(assets) != len(release['assets']) or set(assets) != asset_names():
        raise ValueError('Published inventory mismatch')
    for name, a in assets.items():
        raw = (directory / name).read_bytes()
        url = f'https://github.com/{repo}/releases/download/{tag}/{name}'
        if (a['state'] != 'uploaded' or a['size'] != len(raw) or a['browser_download_url'] != url
                or a.get('digest') != 'sha256:' + hashlib.sha256(raw).hexdigest()):
            raise ValueError('Published metadata differs: ' + name)
    return release


def verify_stable_metadata(repo, version, revision, directory, attempts=12, delay=5):
    # Public API replicas may briefly retain the pre-promotion release state.
    # Retry observations only; never rebuild, replace assets or accept stale state.
    for attempt in range(attempts):
        try:
            release = verify_metadata(repo, version, revision, directory, True)
            if api(repo, '/releases/latest')['id'] != release['id']:
                raise ValueError('Latest mismatch')
            return release
        except (ValueError, urllib.error.URLError):
            if attempt + 1 == attempts: raise
            time.sleep(delay)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--directory', required=True, type=Path)
    p.add_argument('--trust', required=True, type=Path)
    for name in ('version', 'revision', 'repository'): p.add_argument('--' + name, required=True)
    p.add_argument('--stable-metadata-only', action='store_true')
    a = p.parse_args()
    if a.repository != 'psewdon1m-exocortex/gryphon': raise ValueError('Unexpected repository')
    if a.stable_metadata_only:
        release = verify_stable_metadata(a.repository, a.version, a.revision, a.directory)
    else:
        release = verify_metadata(a.repository, a.version, a.revision, a.directory, False)
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp)
            for item in release['assets']:
                name = item['name']
                n, h = download(item['browser_download_url'], dest / name,
                                128 * 1024**2 if name.endswith('.tar.gz') else 2 * 1024**2)
                raw = (a.directory / name).read_bytes()
                if n != len(raw) or h != hashlib.sha256(raw).hexdigest(): raise ValueError('Anonymous byte mismatch')
            der = lambda f: subprocess.check_output(['openssl', 'pkey', '-pubin', '-in', str(f), '-outform', 'DER'])
            if der(dest / 'gryphon.pem') != der(a.trust): raise ValueError('Key differs from trusted Updater pin')
            for runtime in ('linux-x64', 'linux-arm64'):
                name = f'gryphon-linux-release-{runtime}.json'
                subprocess.run([sys.executable, str(Path(__file__).with_name('verify-release-manifest.py')),
                                str(dest / name), str(dest / (name + '.sig.json')), str(a.trust)], check=True)
                m = json.loads((dest / name).read_bytes());artifact = f'gryphon-linux-{runtime}.tar.gz'
                if (m.get('schema') != 'exocortex.gryphon.release.v1' or m.get('product') != 'gryphon-linux'
                        or m.get('version') != a.version or m.get('runtime') != runtime or m.get('artifact') != artifact
                        or m.get('sha256') != hashlib.sha256((dest / artifact).read_bytes()).hexdigest()):
                    raise ValueError('Manifest identity/payload mismatch')
                validate_archive(dest / artifact, a.version, runtime)
    print(json.dumps(dict(status='PASS_STABLE_LATEST_METADATA' if a.stable_metadata_only else
          'PASS_ANONYMOUS_EXACT8_SIGNED_ASSETS_TRUST_ARCHIVES_AND_SOURCE', version=a.version,
          revision=a.revision, assets=8, anonymous=True, nativeARM64Execution=False)))


if __name__ == '__main__': main()

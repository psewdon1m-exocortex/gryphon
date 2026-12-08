"""Check anonymous candidate bytes and trusted archives before promotion."""
import argparse
from functools import partial
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
from release_download import download as download_bounded


def asset_names(with_report=False):
    names = {'bootstrap.sh', 'gryphon.pem', *(name for r in ('linux-x64', 'linux-arm64')
        for name in (f'gryphon-linux-{r}.tar.gz', f'gryphon-linux-release-{r}.json',
                     f'gryphon-linux-release-{r}.json.sig.json'))}
    if with_report:
        names.add('known-problems-report.json')
    return names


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


def download(url, target, maximum):
    download_bounded(url, target, maximum, 120)
    with target.open('rb') as handle:
        return target.stat().st_size, hashlib.file_digest(handle, 'sha256').hexdigest()


def api(repo, route):
    with tempfile.TemporaryDirectory() as temp:
        p = Path(temp) / 'response.json'
        download('https://api.github.com/repos/' + repo + route + '?observed=' + str(time.time_ns()), p, 2 * 1024**2)
        return json.loads(p.read_bytes())


def github_metadata(repo, route, *, token):
    # The Actions token is scoped to metadata. Public payload requests use curl
    # without authentication even when this API path is selected.
    endpoint = 'repos/' + repo + route
    try:
        response = subprocess.run(
            ['gh', 'api', '--hostname', 'github.com', endpoint],
            check=True, stdout=subprocess.PIPE, timeout=15,
            env={**os.environ, 'GH_TOKEN': token},
        ).stdout
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise ValueError('GitHub release metadata request failed') from error
    if len(response) > 2 * 1024**2:
        raise ValueError('GitHub release metadata exceeds its size limit')
    return json.loads(response)


def verify_metadata(repo, version, revision, directory, stable, with_report=False, metadata_api=None):
    fetch = metadata_api or api
    tag = 'gryphon-v' + version
    release = fetch(repo, '/releases/tags/' + tag)
    if release['draft'] or release['prerelease'] == stable or release['tag_name'] != tag:
        raise ValueError('Release visibility/state mismatch')
    ref = fetch(repo, '/git/ref/tags/' + tag)['object']
    for _ in range(4):
        if ref['type'] != 'tag': break
        ref = fetch(repo, '/git/tags/' + ref['sha'])['object']
    if ref['type'] != 'commit' or ref['sha'] != revision: raise ValueError('Tag/source mismatch')
    assets = {a['name']: a for a in release['assets']}
    if len(assets) != len(release['assets']) or set(assets) != asset_names(with_report):
        raise ValueError('Published inventory mismatch')
    for name, a in assets.items():
        raw = (directory / name).read_bytes()
        url = f'https://github.com/{repo}/releases/download/{tag}/{name}'
        if (a['state'] != 'uploaded' or a['size'] != len(raw) or a['browser_download_url'] != url
                or a.get('digest') != 'sha256:' + hashlib.sha256(raw).hexdigest()):
            raise ValueError('Published metadata differs: ' + name)
    return release


def verify_stable_metadata(repo, version, revision, directory, attempts=12, delay=5, with_report=False, metadata_api=None):
    # Public API replicas may briefly retain the pre-promotion release state.
    # Retry observations only; never rebuild, replace assets or accept stale state.
    fetch = metadata_api or api
    for attempt in range(attempts):
        try:
            release = verify_metadata(repo, version, revision, directory, True, with_report, fetch)
            if fetch(repo, '/releases/latest')['id'] != release['id']:
                raise ValueError('Latest mismatch')
            return release
        except ValueError:
            if attempt + 1 == attempts: raise
            time.sleep(delay)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--directory', required=True, type=Path)
    p.add_argument('--trust', required=True, type=Path)
    for name in ('version', 'revision', 'repository'): p.add_argument('--' + name, required=True)
    p.add_argument('--stable-metadata-only', action='store_true')
    p.add_argument('--with-report', action='store_true')
    p.add_argument('--authenticated-metadata', action='store_true')
    a = p.parse_args()
    if a.repository != 'psewdon1m-exocortex/gryphon': raise ValueError('Unexpected repository')
    metadata_api = api
    if a.authenticated_metadata:
        token = os.environ.pop('GH_TOKEN', '')
        os.environ.pop('GITHUB_TOKEN', None)
        if not token:
            p.error('--authenticated-metadata requires GH_TOKEN')
        metadata_api = partial(github_metadata, token=token)
    if a.stable_metadata_only:
        release = verify_stable_metadata(
            a.repository, a.version, a.revision, a.directory, with_report=a.with_report, metadata_api=metadata_api,
        )
    else:
        release = verify_metadata(a.repository, a.version, a.revision, a.directory, False, a.with_report, metadata_api)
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
          'PASS_ANONYMOUS_SIGNED_ASSETS_TRUST_ARCHIVES_AND_SOURCE', version=a.version,
          revision=a.revision, assets=len(asset_names(a.with_report)), anonymous=not a.authenticated_metadata,
          anonymous_assets=not a.stable_metadata_only, nativeARM64Execution=False)))


if __name__ == '__main__': main()

"""Archive boundary regressions; these are not native-runtime checks."""
import importlib.util
import io
import json
from pathlib import Path
import struct
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('published', Path(__file__).with_name('verify-published-assets.py'))
module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class ArchiveBoundaries(unittest.TestCase):
    def check_archive(self, accepted=False, version='0.1.8', protocol=1, machine=62, extra=None):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / 'archive.tar.gz';elf = bytearray(20);elf[:6] = b'\x7fELF\x02\x01'
            struct.pack_into('<H', elf, 18, machine)
            files = {'package.json': json.dumps(dict(name='@exocortex/gryphon', version=version,
                     hostDependencyProtocol=protocol)).encode(), 'runtime/node': bytes(elf),
                     **{n: b'' for n in ['dist/main.js', 'dist/cli.js', 'packaging/linux/install.sh',
                        'packaging/linux/gryphon.service', 'packaging/linux/gryphonctl']}}
            with tarfile.open(p, 'w:gz') as archive:
                for name, raw in files.items():
                    m = tarfile.TarInfo('./' + name);m.mode = 0o755;m.size = len(raw)
                    archive.addfile(m, io.BytesIO(raw))
                if extra: archive.addfile(extra, io.BytesIO(b''))
            if accepted: self.assertEqual(module.validate_archive(p, '0.1.8', 'linux-x64'), 7)
            else:
                with self.assertRaises(ValueError): module.validate_archive(p, '0.1.8', 'linux-x64')

    def test_declared_archive_shape(self): self.check_archive(accepted=True)
    def test_parent_traversal(self): self.check_archive(extra=tarfile.TarInfo('../escape'))
    def test_absolute_path(self): self.check_archive(extra=tarfile.TarInfo('/escape'))
    def test_duplicate_canonical_name(self): self.check_archive(extra=tarfile.TarInfo('package.json'))
    def test_symlink(self):
        m = tarfile.TarInfo('escape');m.type = tarfile.SYMTYPE;m.linkname = '/etc/passwd'
        self.check_archive(extra=m)
    def test_wrong_version(self): self.check_archive(version='0.1.7')
    def test_wrong_host_protocol(self): self.check_archive(protocol=0)
    def test_wrong_architecture(self): self.check_archive(machine=183)


class StablePublication(unittest.TestCase):
    def test_authenticated_metadata_is_a_bounded_github_api_call(self):
        with patch.object(module.subprocess, 'run', return_value=Mock(stdout=b'{"id":7}')) as gh:
            self.assertEqual(module.github_metadata('owner/repo', '/releases/latest', token='fixture'), {'id': 7})
        self.assertEqual(gh.call_args.args[0], ['gh', 'api', '--hostname', 'github.com', 'repos/owner/repo/releases/latest'])
        self.assertEqual(gh.call_args.kwargs['timeout'], 15)
        self.assertEqual(gh.call_args.kwargs['env']['GH_TOKEN'], 'fixture')

    def test_metadata_reader_preserves_the_latest_id_check(self):
        with patch.object(module, 'verify_metadata', return_value={'id': 7}) as metadata:
            fetch = Mock(return_value={'id': 7})
            self.assertEqual(module.verify_stable_metadata('repo', 'v', 'sha', Path('.'), metadata_api=fetch), {'id': 7})
            fetch.assert_called_once_with('repo', '/releases/latest')
            self.assertIs(metadata.call_args.args[-1], fetch)

    def test_stale_public_state_must_converge(self):
        with patch.object(module, 'verify_metadata', side_effect=[ValueError('old state'), {'id': 7}]), \
             patch.object(module, 'api', return_value={'id': 7}), patch.object(module.time, 'sleep') as sleep:
            self.assertEqual(module.verify_stable_metadata('repo', 'v', 'sha', Path('.'), attempts=2), {'id': 7})
            sleep.assert_called_once_with(5)

    def test_latest_must_converge_to_same_release(self):
        with patch.object(module, 'verify_metadata', return_value={'id': 7}), \
             patch.object(module, 'api', side_effect=[{'id': 6}, {'id': 7}]), patch.object(module.time, 'sleep'):
            self.assertEqual(module.verify_stable_metadata('repo', 'v', 'sha', Path('.'), attempts=2), {'id': 7})

    def test_persistent_mismatch_remains_failure(self):
        with patch.object(module, 'verify_metadata', return_value={'id': 7}), \
             patch.object(module, 'api', return_value={'id': 6}), patch.object(module.time, 'sleep'):
            with self.assertRaisesRegex(ValueError, 'Latest mismatch'):
                module.verify_stable_metadata('repo', 'v', 'sha', Path('.'), attempts=2)


if __name__ == '__main__': unittest.main()

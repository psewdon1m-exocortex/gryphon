"""Archive boundary regressions; these are not native-runtime checks."""
import importlib.util
import io
import json
from pathlib import Path
import struct
import tarfile
import tempfile
import unittest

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


if __name__ == '__main__': unittest.main()

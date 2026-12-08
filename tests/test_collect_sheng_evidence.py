"""Linux/macOS mock-ADB integration tests; never contacts real hardware."""

import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'tools' / 'collect_sheng_evidence.py'
SERIAL = 'SENSITIVE-TEST-SERIAL'

FAKE_ADB = r'''#!/usr/bin/env python3
import json, os, pathlib, shlex, sys
base = pathlib.Path(os.environ['FAKE_ROOT'])
case = os.environ['FAKE_CASE']
args = sys.argv[1:]
with (base / 'calls.jsonl').open('a') as log: log.write(json.dumps(args) + '\n')
if args == ['devices']:
    print('List of devices attached')
    print('SENSITIVE-TEST-SERIAL\tdevice')
    if case == 'multiple': print('SECOND-SERIAL\tdevice')
    sys.exit(0)
assert args[:3] == ['-s', 'SENSITIVE-TEST-SERIAL', 'exec-out'], args
prefix, dashc, remote = shlex.split(args[3])
assert prefix in ('sh', 'su') and dashc == '-c'
if 'getprop' in remote:
    identity = 'other-device' if case == 'wrong_device' else 'sheng'
    data = ('ro.product.device=' + identity + '\nro.product.vendor.device=' + identity + '\nro.build.id=TEST\n').encode()
elif 'cat /proc/meminfo' in remote:
    data = b'MemTotal:       23645600 kB\nMemFree: 1000 kB\n'
elif 'cat /proc/iomem' in remote:
    if case == 'read_failure':
        sys.stdout.buffer.write(b'\n__SHENG_EVIDENCE_EXIT__=1\n')
        sys.stderr.write('cat: /proc/iomem: Permission denied\n')
        sys.exit(0)  # Real exec-out may swallow the remote exit code.
    data = b'00000000-00000000 : System RAM\n' if case == 'redacted' else b'880000000-8b5afffff : System RAM\n'
elif 'cat /sys/kernel/debug/memblock/' in remote:
    data = b'   0: 0x0000000080000000..0x0000000080000fff\n'
elif 'cat /proc/partitions' in remote:
    data = b'major minor  #blocks  name\n   8  0  125000000 sda\n'
elif 'for entry in /sys/class/block/sd*' in remote:
    data = b'sda\t/sys/devices/platform/soc/1d84000.ufshc/host0/block/sda\t250000000\t4096\t-\t-\n'
elif 'for directory in /dev/block/by-name' in remote:
    data = b'userdata\t/dev/block/sda35\n'
elif 'cat /sys/firmware/fdt' in remote:
    data = (base / 'source.dtb').read_bytes()
    if case == 'missing_footer':
        sys.stdout.buffer.write(data)
        sys.exit(0)
    if case == 'bad_fdt': data = b'cat: permission denied\r\n'
elif 'cd /sys/firmware/devicetree/base' in remote:
    data = (base / 'source.tar').read_bytes()
else:
    raise AssertionError(remote)
sys.stdout.buffer.write(data + b'\n__SHENG_EVIDENCE_EXIT__=0\n')
'''


@unittest.skipIf(os.name == "nt", "mock adb executable uses a POSIX shebang")
class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.adb = self.root / 'fake adb with spaces'
        self.adb.write_text(FAKE_ADB)
        self.adb.chmod(0o700)
        self.dtb = struct.pack('>II', 0xD00DFEED, 128) + bytes(range(120))
        (self.root / 'source.dtb').write_bytes(self.dtb)
        with tarfile.open(self.root / 'source.tar', 'w') as archive:
            for name, value in [('memory@80000000/reg', b'\x00\r\n\xff'),
                                ('reserved-memory/example/reg', b'\x00\x00\x00\x02'),
                                ('#address-cells', b'\x00\x00\x00\x02'),
                                ('#size-cells', b'\x00\x00\x00\x02')]:
                entry = tarfile.TarInfo(name)
                entry.size = len(value)
                archive.addfile(entry, io.BytesIO(value))

    def tearDown(self):
        self.temp.cleanup()

    def run_case(self, case, *extra):
        output = self.root / 'evidence'
        env = dict(os.environ, FAKE_ROOT=str(self.root), FAKE_CASE=case)
        result = subprocess.run([sys.executable, str(SCRIPT), '--adb', str(self.adb), '--output', str(output), *extra],
                                env=env, capture_output=True, timeout=15)
        summary = json.loads((output / 'summary.json').read_text())
        calls = [json.loads(line) for line in (self.root / 'calls.jsonl').read_text().splitlines()]
        self.assertNotIn(SERIAL, (output / 'summary.json').read_text())
        self.assertNotIn(SERIAL.encode(), result.stdout + result.stderr)
        for call in calls:
            self.assertFalse(set(call) & {'root', 'reboot', 'flash', 'push', 'remount'})
        return result, summary, calls, output

    def test_multiple_devices_refused_without_read(self):
        result, summary, calls, _ = self.run_case('multiple')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(summary['collection_status'], 'blocked')
        self.assertEqual(calls, [['devices']])

    def test_explicit_selector_works_with_multiple_devices(self):
        result, summary, calls, _ = self.run_case('multiple', '--serial', SERIAL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(summary['collection_status'], 'complete')
        self.assertEqual(len(calls), 11)

    def test_non_sheng_refused_after_properties(self):
        result, summary, calls, _ = self.run_case('wrong_device')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(summary['collection_status'], 'blocked')
        self.assertEqual(len(calls), 2)

    def test_binary_preserved_and_no_capacity_claim(self):
        result, summary, calls, output = self.run_case('success')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((output / 'fdt.dtb').read_bytes(), self.dtb)
        self.assertEqual((output / 'dt_memory.tar').read_bytes(), (self.root / 'source.tar').read_bytes())
        self.assertFalse(summary['assessment']['ram_24gb_verified'])
        fdt = next(item for item in summary['items'] if item['name'] == 'fdt')
        self.assertEqual(fdt['sha256'], hashlib.sha256(self.dtb).hexdigest())
        for call in calls[1:]: self.assertTrue(call[3].startswith('sh -c '))

    def test_read_failure_saved_even_if_adb_returns_zero(self):
        result, summary, _, output = self.run_case('read_failure')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(summary['collection_status'], 'partial')
        iomem = next(item for item in summary['items'] if item['name'] == 'iomem')
        self.assertEqual(iomem['status'], 'failed')
        self.assertEqual(iomem['exit_code'], 1)
        self.assertEqual(iomem['adb_exit_code'], 0)
        self.assertIn('Permission denied', (output / 'iomem.txt.stderr.txt').read_text())
        self.assertTrue((output / 'fdt.dtb').exists())

    def test_su_only_applies_to_evidence_reads(self):
        result, _, calls, _ = self.run_case('success', '--su')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(calls[1][3].startswith('sh -c '))
        for call in calls[2:]: self.assertTrue(call[3].startswith('su -c '))

    def test_redacted_iomem_is_not_success(self):
        result, summary, _, _ = self.run_case('redacted')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(next(i for i in summary['items'] if i['name'] == 'iomem')['status'], 'redacted')

    def test_invalid_fdt_is_retained_without_success_claim(self):
        result, summary, _, output = self.run_case('bad_fdt')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(next(i for i in summary['items'] if i['name'] == 'fdt')['status'], 'invalid')
        self.assertEqual((output / 'fdt.dtb').read_bytes(), b'cat: permission denied\r\n')

    def test_missing_remote_status_is_not_success(self):
        result, summary, _, output = self.run_case('missing_footer')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(next(i for i in summary['items'] if i['name'] == 'fdt')['status'], 'error')
        self.assertEqual((output / 'fdt.dtb').read_bytes(), self.dtb)


if __name__ == '__main__':
    unittest.main(verbosity=2)

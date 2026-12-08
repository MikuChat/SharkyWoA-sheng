#!/usr/bin/env python3
"""Host-only firmware selection regression tests; never contacts a tablet.

Run with: python3 tests/test_custom_uefi_selection.py

The real shell installer and payload generator run only with --dry-run. Every
release fixture, custom firmware file, and generated payload is temporary.
Device/download/image tools are fail-closed mocks; no ISO is read or downloaded.
The BAT checks cover encoding and its embedded Python, not Windows cmd execution.
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "installer/install.sh"
BASH = shutil.which("bash")
UNEXPECTED = "UNEXPECTED_EXTERNAL_OPERATION"


@unittest.skipIf(os.name == "nt" or not BASH, "requires POSIX bash")
class CustomFirmwareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sheng-custom-uefi-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.release = self.base / "release fixture"
        for directory in ("installer", "scripts", "dist/drivers"):
            (self.release / directory).mkdir(parents=True)
        for relative in (
            "installer/generate_payload.py",
            "installer/gen_dual_gpt.py",
            "scripts/WinShengInit.ps1",
            "scripts/FixWcn7850PciePm.ps1",
        ):
            shutil.copy2(ROOT / relative, self.release / relative)
        for name, contents in {
            "UEFI-sheng.img": b"STOCK8_IMG",
            "UEFI-sheng-12gb.img": b"STOCK12_IMG",
            "SILICIUM_UEFI.fd": b"STOCK8_FD",
            "SILICIUM_UEFI_12GB.fd": b"STOCK12_FD",
            "BootShim.Dualboot.bin": b"SHIM",
        }.items():
            (self.release / "dist" / name).write_bytes(contents)
        custom = self.base / "custom firmware with spaces"
        custom.mkdir()
        self.image = custom / "24gb.img"
        self.fd = custom / "24gb.fd"
        self.image.write_bytes(b"CUSTOM24_IMG")
        self.fd.write_bytes(b"CUSTOM24_FD")

        # The installer prepends system directories to PATH. Shell functions
        # also intercept direct calls, so an installed fastboot/curl cannot win.
        mock_bin = self.base / "mock-bin"
        mock_bin.mkdir()
        names = ("fastboot", "adb", "curl", "wimlib-imagex", "mcopy", "mkfs.vfat", "mkfs.fat")
        functions = []
        for name in names:
            body = f'echo "{UNEXPECTED}: {name}" >&2; return 95;'
            functions.append(f"function {name}() {{ {body} }}\n")
            executable = mock_bin / name
            executable.write_text(f'#!/bin/sh\necho "{UNEXPECTED}: {name}" >&2\nexit 95\n')
            executable.chmod(0o700)
        bash_env = self.base / "bash-env"
        bash_env.write_text("".join(functions))
        self.env = {
            key: value for key, value in os.environ.items()
            if key not in {"UEFI_IMG", "UEFI_FD", "WORK_DIR", "WINSHENG_E2E_STRESS_FLAG"}
            and not key.startswith("BASH_FUNC_")
        }
        self.env.update(BASH_ENV=str(bash_env), PATH=str(mock_bin) + os.pathsep + self.env.get("PATH", ""))

    def run_installer(self, name, args, env_extra=None):
        work = self.base / ("work-" + name)
        env = dict(self.env, WORK_DIR=str(work))
        env.update(env_extra or {})
        result = subprocess.run(
            [BASH, str(INSTALLER), "--non-interactive", "--dry-run",
             "--release-dir", str(self.release), *map(str, args)],
            cwd=self.base, env=env, text=True, capture_output=True, timeout=20,
        )
        output = result.stdout + result.stderr
        self.assertNotIn(UNEXPECTED, output, output)
        self.assertFalse((work / "winstage.img").exists())
        self.assertFalse((work / "Win11_ARM64_en-US.iso").exists())
        return result, output, work / "payload"

    def test_invalid_custom_firmware_fails_before_download_or_payload(self):
        cases = [
            ("24-no-image", ["--ram", "24"], {}, "explicit --uefi"),
            ("24-env-only", ["--ram", "24"], {"UEFI_IMG": str(self.image)}, "explicit --uefi"),
            ("24-dualboot-no-fd", ["--ram", "24", "--uefi", self.image,
                                     "--flash-uefi", "dualboot"], {}, "requires --uefi-fd"),
            ("8-custom-auto-no-fd", ["--ram", "8", "--uefi", self.image,
                                     "--flash-uefi", "auto"], {}, "requires --uefi-fd"),
            ("12-custom-yes-no-fd", ["--ram", "12", "--uefi", self.image,
                                     "--flash-uefi", "yes"], {}, "requires --uefi-fd"),
            ("24-default-update-no-fd", ["--ram", "24", "--uefi", self.image,
                                         "--update-drivers"], {}, "requires --uefi-fd"),
            ("fd-without-image", ["--ram", "12", "--uefi-fd", self.fd], {},
             "requires a matching custom --uefi"),
            ("missing-custom-fd", ["--ram", "24", "--uefi", self.image,
                                    "--uefi-fd", self.fd.with_name("missing.fd")], {},
             "Custom UEFI FD not found"),
            ("missing-custom-image", ["--ram", "24", "--uefi", self.image.with_name("missing.img")], {},
             "Custom UEFI image not found"),
        ]
        for name, args, extra, error in cases:
            with self.subTest(name=name):
                result, output, payload = self.run_installer(name, ["--download-iso", *args], extra)
                self.assertEqual(result.returncode, 1, output)
                self.assertIn(error, output)
                # Before the banner means validation also precedes discovery,
                # downloader and generator; --dry-run is an extra safety layer.
                self.assertNotIn("One-Click Windows", output)
                self.assertNotIn("auto-download", output)
                self.assertFalse(payload.exists())

    def test_exact_firmware_bytes_reach_real_payload_generator(self):
        custom = ["--ram", "24", "--uefi", self.image]
        pair = [*custom, "--uefi-fd", self.fd]
        cases = [
            ("24-temporary", [*custom, "--flash-uefi", "no"], None),
            ("24-legacy", [*custom, "--flash-uefi", "legacy-slot"], None),
            ("24-dualboot", [*pair, "--flash-uefi", "dualboot"], (b"CUSTOM24_IMG", b"CUSTOM24_FD")),
            ("24-default-update", [*pair, "--update-drivers"], (b"CUSTOM24_IMG", b"CUSTOM24_FD")),
            ("stock8-dualboot", ["--ram", "8", "--flash-uefi", "dualboot"], (b"STOCK8_IMG", b"STOCK8_FD")),
            ("stock12-update", ["--ram", "12", "--update-drivers"], (b"STOCK12_IMG", b"STOCK12_FD")),
            ("stock12-temporary", ["--ram", "12", "--flash-uefi", "no"], None),
        ]
        for name, args, expected in cases:
            with self.subTest(name=name):
                result, output, payload = self.run_installer(name, args)
                self.assertEqual(result.returncode, 0, output)
                self.assertIn("[DRY-RUN] Payload generated", output)
                self.assertTrue((payload / "WinShengPeInstall.cmd").is_file())
                image = payload / "WinSheng/UEFI-update.img"
                fd = payload / "WinSheng/UEFI-update.fd"
                shim = payload / "WinSheng/BootShim.Dualboot.bin"
                if expected is None:
                    self.assertFalse(image.exists())
                    self.assertFalse(fd.exists())
                    self.assertFalse(shim.exists())
                else:
                    self.assertEqual(image.read_bytes(), expected[0])
                    self.assertEqual(fd.read_bytes(), expected[1])
                    self.assertEqual(shim.read_bytes(), b"SHIM")

    def test_shell_syntax(self):
        subprocess.run([BASH, "-n", str(INSTALLER)], check=True, timeout=10)


class BatchFileChecks(unittest.TestCase):
    def test_crlf_and_embedded_python_syntax(self):
        path = ROOT / "installer/install.bat"
        raw = path.read_bytes()
        without_crlf = raw.replace(b"\r\n", b"")
        self.assertNotIn(b"\n", without_crlf, "BAT contains bare LF")
        self.assertNotIn(b"\r", without_crlf, "BAT contains bare CR")
        text = raw.decode("utf-8").replace("\r\n", "\n")
        marker = "\n#===WINSHENG_HOST_HELPER_PY===\n"
        self.assertEqual(text.count(marker), 1)
        compile(text.split(marker, 1)[1], str(path) + ":embedded-python", "exec")


if __name__ == "__main__":
    unittest.main(verbosity=2)

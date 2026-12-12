import os
import subprocess
import tempfile
import unittest
from pathlib import Path


INSTALLER = Path(__file__).resolve().parents[1] / "mac" / "Access-Kur.command"


class MacOSPreflightTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.work = self.root / "external volume" / "new work" / "nested"
        self.work.parents[1].mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "commands"
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.defpath}",
            "HOME": str(self.home),
            "ACCESS_WORK": str(self.work),
            "TEST_LOG": str(self.log),
            "TEST_ARCH": "arm64",
            "TEST_OS": "Darwin",
            "TEST_KIB": str(50 * 1024**2),
        }
        self.stub("uname", 'case "$1" in -s) echo "$TEST_OS";; -m) echo "$TEST_ARCH";; *) exit 98;; esac')
        self.stub(
            "df",
            """
            printf 'df:%s\n' "$2" >> "$TEST_LOG"
            [ "$TEST_KIB" != "bad-result" ] || exit 1
            printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\n'
            printf 'test 100000000 100 %s 1%% /\n' "$TEST_KIB"
            """,
        )
        self.stub("find", "exit 0")
        for command in ("curl", "hdiutil", "open", "osascript", "osacompile", "ditto"):
            self.stub(command, 'printf "side effect:%s\n" "$0" >> "$TEST_LOG"; exit 91')

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        path.chmod(0o755)

    def invoke(self, *args):
        return subprocess.run(
            ["/bin/bash", str(INSTALLER), *args],
            cwd=self.root, env=self.env, text=True, capture_output=True, timeout=5,
            check=False,
        )

    def assert_no_setup(self):
        self.assertFalse(self.work.exists())
        commands = self.log.read_text(encoding="utf-8") if self.log.exists() else ""
        self.assertNotIn("side effect:", commands)
        return commands

    def test_check_uses_work_volume_and_has_no_setup_side_effects(self):
        result = self.invoke("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("37 GB", result.stdout)
        self.assertIn(f"df:{self.work.parents[1]}", self.assert_no_setup())

    def test_dry_run_uses_the_same_read_only_path(self):
        self.env["DRY_RUN"] = "1"
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_no_setup()

    def test_downloaded_iso_reduces_space_requirement(self):
        iso = self.root / "Windows arm64.iso"
        iso.touch()
        self.env.update(ACCESS_ISO=iso.name, TEST_KIB=str(30 * 1024**2))
        result = self.invoke("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(iso), result.stdout)
        self.assertIn("30 GB", result.stdout)
        self.assert_no_setup()

    def test_explicit_missing_iso_fails_before_install(self):
        self.env["ACCESS_ISO"] = "missing.iso"
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertIn("ACCESS_ISO", result.stderr)
        self.assert_no_setup()

    def test_unsupported_host_fails_without_ui(self):
        self.env["TEST_OS"] = "Linux"
        result = self.invoke("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Apple Silicon", result.stderr)
        self.assert_no_setup()

    def test_unavailable_disk_measurement_fails_cleanly(self):
        self.env["TEST_KIB"] = "bad-result"
        result = self.invoke("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ölçülemedi", result.stderr)
        self.assert_no_setup()

    def test_exact_space_boundary_and_one_block_below(self):
        required = 37 * 1024**2
        for space, code in [(required, 0), (required - 1, 1)]:
            with self.subTest(space=space):
                self.env["TEST_KIB"] = str(space)
                result = self.invoke("--check")
                self.assertEqual(result.returncode, code, result.stderr)
                self.assert_no_setup()

    def test_non_directory_work_ancestor_is_rejected(self):
        self.work.parent.touch()
        result = self.invoke("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("dizin", result.stderr)
        self.assert_no_setup()


if __name__ == "__main__":
    unittest.main()

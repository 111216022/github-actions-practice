import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.crypto_testcases import encrypt, embedded_secret


ROOT = Path(__file__).resolve().parents[1]
CLI = "validator.exe" if os.name == "nt" else "validator"
CORRECT = "import sys\nprint(sum(map(int, sys.stdin.read().split())))\n"


class CertificateLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="validator certificate ")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / "測試 project"
        self.folder.mkdir()
        shutil.copy2(ROOT / CLI, self.folder / CLI)
        (self.folder / "testcases.json.enc").write_bytes(encrypt(
            (ROOT / "testcases/testcases.json").read_bytes(),
            embedded_secret(ROOT / "validator.cpp"),
        ))
        self.script = self.folder / "hello.py"
        self.script.write_text(CORRECT, encoding="utf-8")
        self.certificate = self.folder / "certificate.json"

    def run_validator(self):
        # 刻意由另一個目錄啟動，憑證與測資路徑仍須以 exe 所在目錄為準。
        return subprocess.run(
            [str(self.folder / CLI)], cwd=self.temp.name,
            capture_output=True, encoding="utf-8", timeout=25,
        )

    def seed_certificate(self):
        self.certificate.write_text("old certificate", encoding="utf-8")

    def assert_failure_removes_certificate(self, code):
        result = self.run_validator()
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertFalse(self.certificate.exists(), result.stdout + result.stderr)
        return result

    def test_success_then_wrong_answer_removes_actual_certificate(self):
        result = self.run_validator()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(self.certificate.read_text(encoding="utf-8"))["payload"]
        self.assertEqual(payload["passed"], 12)
        self.assertEqual(payload["total"], 12)
        self.script.write_text('print("WRONG")\n', encoding="utf-8")
        result = self.assert_failure_removes_certificate(1)
        self.assertEqual(result.stdout.count("Testcase:"), 12)
        # 再次全部通過時仍可重新核發。
        self.script.write_text(CORRECT, encoding="utf-8")
        self.assertEqual(self.run_validator().returncode, 0)
        self.assertTrue(self.certificate.is_file())

    def test_one_failed_case_is_enough_to_remove_certificate(self):
        self.seed_certificate()
        self.script.write_text(
            'import sys\nnumbers = list(map(int, sys.stdin.read().split()))\n'
            'print("WRONG" if numbers == [2, 3] else sum(numbers))\n',
            encoding="utf-8",
        )
        result = self.assert_failure_removes_certificate(1)
        self.assertEqual(result.stdout.count("PASS："), 11)
        self.assertEqual(result.stdout.count("FAIL："), 1)

    def test_wrong_answer_without_old_certificate(self):
        self.script.write_text('print("WRONG")\n', encoding="utf-8")
        self.assert_failure_removes_certificate(1)

    def test_runtime_error_removes_certificate(self):
        self.seed_certificate()
        self.script.write_text('raise RuntimeError("broken")\n', encoding="utf-8")
        self.assert_failure_removes_certificate(1)

    def test_timeout_removes_certificate(self):
        self.seed_certificate()
        self.script.write_text(
            'import sys, time\nnumbers = list(map(int, sys.stdin.read().split()))\n'
            'if numbers == [2, 3]: time.sleep(10)\nprint(sum(numbers))\n',
            encoding="utf-8",
        )
        result = self.assert_failure_removes_certificate(1)
        self.assertIn("逾時", result.stdout)

    def test_tampered_header_nonce_ciphertext_and_tag_remove_certificate(self):
        encrypted = self.folder / "testcases.json.enc"
        original = encrypted.read_bytes()
        for offset in (0, 16, 28, len(original) - 1):
            with self.subTest(offset=offset):
                self.seed_certificate()
                modified = bytearray(original)
                modified[offset] ^= 1
                encrypted.write_bytes(modified)
                result = self.assert_failure_removes_certificate(2)
                self.assertIn("Decryption failed", result.stderr)
                self.assertNotIn("Testcase:", result.stdout)

    def test_missing_required_files_remove_certificate(self):
        for name in ("hello.py", "testcases.json.enc"):
            with self.subTest(name=name):
                path = self.folder / name
                original = path.read_bytes()
                path.unlink()
                self.seed_certificate()
                self.assert_failure_removes_certificate(2)
                path.write_bytes(original)

    def test_cannot_remove_certificate_reports_error(self):
        self.certificate.mkdir()
        marker = self.certificate / "keep.txt"
        marker.write_text("do not delete", encoding="utf-8")
        result = self.run_validator()
        self.assertEqual(result.returncode, 2)
        self.assertIn("Certificate path is a directory", result.stderr)
        self.assertNotIn("Testcase:", result.stdout)
        self.assertTrue(marker.is_file())

    def test_failure_cleans_certificate_created_during_execution(self):
        self.script.write_text(
            'from pathlib import Path\n'
            'Path("certificate.json").write_text("invalid")\nprint("WRONG")\n',
            encoding="utf-8",
        )
        self.assert_failure_removes_certificate(1)


if __name__ == "__main__":
    unittest.main()

"""Trust-boundary regressions against the actual distributed validator binary."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import crypto_testcases as crypto


ROOT = Path(__file__).resolve().parents[1]
CLI = "validator.exe" if os.name == "nt" else "validator"


class TrustedTestcasesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="trusted testcases ")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        shutil.copy2(ROOT / CLI, self.folder / CLI)
        self.source = self.folder / "validator.cpp"
        shutil.copy2(ROOT / "validator.cpp", self.source)
        self.data = (ROOT / "testcases/testcases.json").read_bytes()
        self.secret = crypto.embedded_secret(self.source)
        self.plain = self.folder / "testcases.json"
        self.plain.write_bytes(self.data)
        self.encrypted = self.folder / "testcases.json.enc"
        self.encrypted.write_bytes(crypto.encrypt(self.data, self.secret))
        self.script = self.folder / "hello.py"
        self.script.write_text("import sys; print(sum(map(int, sys.stdin.read().split())))", encoding="utf-8")
        self.certificate = self.folder / "certificate.json"
        self.certificate.write_text("old certificate", encoding="utf-8")

    def run_validator(self):
        return subprocess.run([str(self.folder / CLI)], cwd=self.folder,
                              capture_output=True, encoding="utf-8", timeout=25)

    def encrypt_cli(self, *extra):
        return subprocess.run([
            sys.executable, str(ROOT / "scripts/crypto_testcases.py"), "encrypt",
            "--input", str(self.plain), "--output", str(self.encrypted),
            "--validator-source", str(self.source), *extra,
        ], capture_output=True, encoding="utf-8", timeout=10)

    def test_repository_pin_and_ciphertext_match_exact_plaintext(self):
        self.assertEqual(crypto.embedded_tests_sha256(self.source.read_bytes()),
                         hashlib.sha256(self.data).hexdigest())
        self.assertEqual(crypto.decrypt((ROOT / "testcases.json.enc").read_bytes(), self.secret), self.data)

    def test_same_plaintext_reencrypted_with_new_nonce_is_accepted(self):
        first_ciphertext = self.encrypted.read_bytes()
        result = self.encrypt_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(first_ciphertext, self.encrypted.read_bytes())
        # The plaintext and source are not needed at runtime.
        self.plain.unlink()
        self.source.unlink()
        result = self.run_validator()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = crypto.verify_certificate(self.certificate.read_bytes(), (ROOT / "keys/public_key.pem").read_bytes())
        self.assertEqual(payload["tests_sha256"], hashlib.sha256(self.data).hexdigest())
        self.assertEqual(payload["passed"], len(json.loads(self.data)))

    def test_replaced_plaintext_and_valid_reencrypted_ciphertext_are_rejected(self):
        self.script.write_text(
            "from pathlib import Path; Path('executed').touch(); print(0)", encoding="utf-8")
        variants = [
            b'[{"id":"forged","input":"anything","expected":"0"}]',
            self.data + b" ",
            b"\xef\xbb\xbf" + self.data,
            self.data.replace(b"\n", b"\r\n"),
        ]
        for changed in variants:
            with self.subTest(digest=hashlib.sha256(changed).hexdigest()):
                self.plain.write_bytes(changed)
                self.encrypted.write_bytes(crypto.encrypt(changed, self.secret))
                self.assertEqual(crypto.decrypt(self.encrypted.read_bytes(), self.secret), changed)
                self.certificate.write_text("old certificate", encoding="utf-8")
                result = self.run_validator()
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("Testcases SHA-256 mismatch", result.stderr)
                self.assertFalse((self.folder / "executed").exists())
                self.assertFalse(self.certificate.exists())

    def test_ordinary_encryption_cannot_silently_update_trust(self):
        source, encrypted = self.source.read_bytes(), self.encrypted.read_bytes()
        self.plain.write_bytes(self.data + b" ")
        result = self.encrypt_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertEqual(self.source.read_bytes(), source)
        self.assertEqual(self.encrypted.read_bytes(), encrypted)

    def test_explicit_pin_updates_source_but_cannot_change_existing_executable(self):
        changed = self.data + b" "
        self.plain.write_bytes(changed)
        source = self.source.read_bytes()
        result = self.encrypt_cli("--pin-tests-sha256")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rebuild validator", result.stdout)
        self.assertEqual(crypto.decrypt(self.encrypted.read_bytes(), self.secret), changed)
        self.assertEqual(self.source.read_bytes(), source.replace(
            hashlib.sha256(self.data).hexdigest().encode(), hashlib.sha256(changed).hexdigest().encode()))
        result = self.run_validator()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertFalse(self.certificate.exists())

    def test_missing_or_duplicate_pin_is_rejected_without_writes(self):
        source = self.source.read_bytes()
        encrypted = self.encrypted.read_bytes()
        for broken in (source.replace(b"TRUSTED_TESTS_SHA256", b"OTHER_TESTS_SHA256"), source + source):
            with self.subTest(size=len(broken)):
                self.source.write_bytes(broken)
                result = self.encrypt_cli("--pin-tests-sha256")
                self.assertEqual(result.returncode, 2)
                self.assertEqual(self.source.read_bytes(), broken)
                self.assertEqual(self.encrypted.read_bytes(), encrypted)

    def test_failed_encryption_output_does_not_update_pin(self):
        source = self.source.read_bytes()
        self.plain.write_bytes(self.data + b" ")
        self.encrypted.unlink()
        self.encrypted.mkdir()
        result = self.encrypt_cli("--pin-tests-sha256")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.source.read_bytes(), source)

    def test_pin_and_encryption_use_same_snapshot_even_if_input_changes(self):
        encrypt = crypto.encrypt

        def change_file_after_encryption(data, secret):
            result = encrypt(data, secret)
            self.plain.write_bytes(data + b" ")
            return result

        args = ["crypto_testcases.py", "encrypt", "--input", str(self.plain),
                "--output", str(self.encrypted), "--validator-source", str(self.source), "--pin-tests-sha256"]
        with patch.object(sys, "argv", args), patch.object(crypto, "encrypt", side_effect=change_file_after_encryption):
            crypto.main()
        self.assertNotEqual(self.plain.read_bytes(), self.data)
        self.assertEqual(crypto.decrypt(self.encrypted.read_bytes(), self.secret), self.data)
        self.assertEqual(crypto.embedded_tests_sha256(self.source.read_bytes()), hashlib.sha256(self.data).hexdigest())


if __name__ == "__main__":
    unittest.main()

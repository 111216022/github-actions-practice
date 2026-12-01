import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidTag, InvalidSignature
from scripts.crypto_testcases import decrypt, encrypt, generate_keys, generate_secret, verify_certificate


ROOT = Path(__file__).resolve().parents[1]


class CryptoTestcasesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="encrypted testcase ")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.private = self.folder / "private.pem"
        self.public = self.folder / "public.pem"
        generate_keys(self.private, self.public)
        self.secret = self.folder / "secret.hex"
        generate_secret(self.secret)
        self.data = json.dumps([
            {"id": "空白", "input": "  2\t3\r\n", "expected": "5\n"},
            {"id": "zero", "input": "0 0\n", "expected": "0\n"},
        ], ensure_ascii=False).encode("utf-8")
        self.encrypted = self.folder / "測資.json.enc"
        self.encrypted.write_bytes(encrypt(self.data, self.secret.read_bytes()))

    def test_roundtrip_preserves_bytes_and_randomizes_ciphertext(self):
        self.assertEqual(decrypt(self.encrypted.read_bytes(), self.secret.read_bytes()), self.data)
        self.assertNotEqual(encrypt(self.data, self.secret.read_bytes()), self.encrypted.read_bytes())

    def test_tampered_ciphertext_and_wrong_key_are_rejected(self):
        data = bytearray(self.encrypted.read_bytes())
        data[-1] ^= 1
        with self.assertRaises(InvalidTag):
            decrypt(bytes(data), self.secret.read_bytes())
        other = self.folder / "other.pem"
        generate_secret(other)
        with self.assertRaises(InvalidTag):
            decrypt(self.encrypted.read_bytes(), other.read_bytes())

    def test_bad_format_and_schema_are_rejected(self):
        for data in (b"", b"not encrypted", self.encrypted.read_bytes()[:30]):
            with self.subTest(data=data[:10]), self.assertRaises(ValueError):
                decrypt(data, self.secret.read_bytes())
        for data in (b"[]", b"{}", b"not json", b'[{"id":"x","input":1,"expected":""}]'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                encrypt(data, self.secret.read_bytes())

    def test_keygen_does_not_overwrite_keys(self):
        original = self.private.read_bytes()
        with self.assertRaises(ValueError):
            generate_keys(self.private, self.public)
        self.assertEqual(self.private.read_bytes(), original)

    def run_validator(self, script="import sys; print(sum(map(int, sys.stdin.read().split())))", *extra, embedded=False):
        cli = "validator.exe" if os.name == "nt" else "validator"
        shutil.copy2(ROOT / cli, self.folder / cli)
        (self.folder / "hello.py").write_text(script, encoding="utf-8")
        key_args = ["--secret-key", str(self.secret), "--certificate", str(self.folder / "certificate.json")]
        if not embedded:
            key_args += ["--private-key", str(self.private)]
        (self.folder / "certificate.json").unlink(missing_ok=True)
        return subprocess.run([
            str(self.folder / cli), "--python", sys.executable,
            "--testcases", str(self.encrypted), *key_args, *extra,
        ], cwd=self.folder, capture_output=True, encoding="utf-8", timeout=20)

    def test_embedded_signing_key(self):
        self.private.unlink()
        result = self.run_validator(embedded=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = verify_certificate((self.folder / "certificate.json").read_bytes(), (ROOT / "keys/public_key.pem").read_bytes())
        self.assertTrue(payload["passed"])

    def test_signatures_cover_pass_fail_and_reject_tampering(self):
        for script, passed in (("print(5)", False), ("import sys; print(sum(map(int, sys.stdin.read().split())))", True)):
            result = self.run_validator(script)
            self.assertEqual(result.returncode, 0 if passed else 1, result.stderr)
            data = (self.folder / "certificate.json").read_bytes()
            payload = verify_certificate(data, self.public.read_bytes())
            self.assertEqual(payload["passed"], passed)
            envelope = json.loads(data)
            envelope["payload"] += " "
            with self.assertRaises(InvalidSignature):
                verify_certificate(json.dumps(envelope), self.public.read_bytes())
            other = self.folder / ("other" + str(passed) + ".pem")
            generate_keys(other, other.with_suffix(".pub"))
            with self.assertRaises(InvalidSignature):
                verify_certificate(data, other.with_suffix(".pub").read_bytes())

    def test_explicit_missing_signing_key_does_not_fall_back(self):
        self.private.unlink()
        self.assertEqual(self.run_validator().returncode, 2)

    def test_native_wrong_aes_key_prevents_execution_and_certificate(self):
        self.secret.write_text("00" * 32)
        result = self.run_validator("print('MUST NOT EXECUTE')")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("MUST NOT EXECUTE", result.stdout)
        self.assertFalse((self.folder / "certificate.json").exists())

    def test_validator_runs_all_cases_without_plaintext_file(self):
        result = self.run_validator()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("PASS"), 2)
        self.assertFalse((self.folder / "測資.json").exists())

    def test_native_decryption_needs_no_python_crypto_package_or_helper(self):
        # Force cryptography imports to fail even when the test runner has it installed.
        (self.folder / "cryptography.py").write_text("raise ImportError('unavailable')", encoding="utf-8")
        result = self.run_validator(
            "import importlib.util, sys; "
            "assert importlib.util.find_spec('cryptography').origin.endswith('cryptography.py'); "
            "print(sum(map(int, sys.stdin.read().split())))"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.folder / "scripts").exists())

    def test_native_parser_rejects_authenticated_invalid_json_before_execution(self):
        invalid = [b'not json', b'[]', b'{}', b'[{"id":"x","input":1,"expected":""}]',
                   b'[{"id":"","input":"","expected":""}]',
                   b'[{"id":"x","input":"","expected":""},{"id":"x","input":"","expected":""}]',
                   b'[{"id":"x","input":"\\ud800","expected":""}]']
        for data in invalid:
            with self.subTest(data=data):
                # Bypass producer validation to exercise the native consumer independently.
                with patch("scripts.crypto_testcases.validate_cases"):
                    encrypted = encrypt(data, self.secret.read_bytes())
                self.encrypted.write_bytes(encrypted)
                result = self.run_validator("print('MUST NOT EXECUTE')")
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn("MUST NOT EXECUTE", result.stdout)

    def test_native_parser_preserves_unicode_nul_and_whitespace(self):
        value = "中文😀\x00\t \r\n\n"
        data = json.dumps([{"id": "unicode", "input": value, "expected": value}], ensure_ascii=True).encode()
        self.encrypted.write_bytes(encrypt(b"\xef\xbb\xbf" + data, self.secret.read_bytes()))
        result = self.run_validator("import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_native_decryption_rejects_corrupt_headers_and_truncation(self):
        original = self.encrypted.read_bytes()
        for offset in (0, 16, 81, 113, len(original) - 1):
            with self.subTest(offset=offset):
                data = bytearray(original)
                data[offset] ^= 1
                self.encrypted.write_bytes(data)
                result = self.run_validator("print('MUST NOT EXECUTE')")
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("MUST NOT EXECUTE", result.stdout)
        self.encrypted.write_bytes(original[:50])
        self.assertEqual(self.run_validator().returncode, 2)

    def test_validator_continues_after_wrong_answer(self):
        result = self.run_validator("print(0)")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.count("FAIL"), 1)
        self.assertEqual(result.stdout.count("PASS"), 1)

    def test_validator_rejects_tampering_before_running_hello(self):
        data = bytearray(self.encrypted.read_bytes())
        data[-1] ^= 1
        self.encrypted.write_bytes(data)
        result = self.run_validator("print('MUST NOT EXECUTE')")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("MUST NOT EXECUTE", result.stdout)
        self.assertIn("Decryption failed", result.stderr)

    def test_timeout_applies_to_each_case(self):
        result = self.run_validator("import time; time.sleep(5)", "--timeout", "0.1")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.count("FAIL"), 2)


if __name__ == "__main__":
    unittest.main()

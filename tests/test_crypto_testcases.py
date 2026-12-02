import json
import hashlib
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidTag, InvalidSignature
from scripts.crypto_testcases import decrypt, encrypt, generate_keys, generate_secret, verify_certificate, verify_testcases, canonical_json, certificate_passed, embedded_secret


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

    def test_embedded_aes_key_without_external_key_file(self):
        self.encrypted.write_bytes(encrypt(self.data, embedded_secret(ROOT / "validator.cpp")))
        self.secret.unlink()
        result = self.run_validator("import sys; print(sum(map(int, sys.stdin.read().split())))", "--secret-key=")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.secret.exists())
        self.assertTrue((self.folder / "certificate.json").exists())

    def test_missing_explicit_aes_key_does_not_fall_back(self):
        self.encrypted.write_bytes(encrypt(self.data, embedded_secret(ROOT / "validator.cpp")))
        self.secret.unlink()
        result = self.run_validator("print('MUST NOT EXECUTE')")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("MUST NOT EXECUTE", result.stdout)

    def test_embedded_signing_key(self):
        self.private.unlink()
        result = self.run_validator(embedded=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = verify_certificate((self.folder / "certificate.json").read_bytes(), (ROOT / "keys/public_key.pem").read_bytes())
        self.assertTrue(payload["passed"])

    def test_binary_does_not_contain_plaintext_embedded_keys(self):
        from cryptography.hazmat.primitives import serialization

        cli = ROOT / ("validator.exe" if os.name == "nt" else "validator")
        binary = cli.read_bytes()
        secret = embedded_secret(ROOT / "validator.cpp")
        self.assertTrue(secret not in binary, "AES hex key found in binary")
        self.assertTrue(bytes.fromhex(secret.decode("ascii")) not in binary, "Raw AES key found in binary")
        source = (ROOT / "validator.cpp").read_text(encoding="utf-8")
        shares = []
        for suffix in ("DATA", "MASK"):
            body = re.search(rf"EMBEDDED_PRIVATE_KEY_{suffix}\[\] = \{{([^}}]+)\}};", source).group(1)
            shares.append(bytes(int(t.strip(), 16) for t in body.strip().rstrip(",").split(",")))
        pem = bytes(a ^ b for a, b in zip(*shares))
        self.assertTrue(pem not in binary, "Private PEM found in binary")
        for line in pem.splitlines()[1:-1]:
            self.assertTrue(line not in binary, "Private PEM body found in binary")
        key = serialization.load_pem_private_key(pem, password=None)
        self.assertTrue(key.private_numbers().private_value.to_bytes(32, "big") not in binary, "Private scalar found in binary")

    def test_only_all_passed_results_are_signed_and_reject_tampering(self):
        for script, passed in (("print(5)", False), ("import sys; print(sum(map(int, sys.stdin.read().split())))", True)):
            result = self.run_validator(script)
            self.assertEqual(result.returncode, 0 if passed else 1, result.stderr)
            if not passed:
                self.assertFalse((self.folder / "certificate.json").exists())
                self.assertIn("Certificate skipped", result.stdout)
                continue
            self.assertIn(str(self.folder / "certificate.json"), result.stdout)
            data = (self.folder / "certificate.json").read_bytes()
            payload = verify_certificate(data, self.public.read_bytes())
            self.assertEqual(certificate_passed(payload), passed)
            envelope = json.loads(data)
            envelope["payload"]["passed"] = False
            with self.assertRaises(InvalidSignature):
                verify_certificate(json.dumps(envelope), self.public.read_bytes())
            other = self.folder / ("other" + str(passed) + ".pem")
            generate_keys(other, other.with_suffix(".pub"))
            with self.assertRaises(InvalidSignature):
                verify_certificate(data, other.with_suffix(".pub").read_bytes())

    def test_certificate_binds_source_counts_and_runtime(self):
        script = "# 中文測試😀\x7f\t\nimport sys, time\ntime.sleep(0.05)\nprint(sum(map(int, sys.stdin.read().split())))\n"
        result = self.run_validator(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = (self.folder / "certificate.json").read_bytes()
        payload = verify_certificate(data, self.public.read_bytes())
        source = (self.folder / "hello.py").read_bytes()
        self.assertEqual(payload["format"], "validator-certificate-v4")
        self.assertEqual(payload["source_code"].encode("utf-8"), source)
        self.assertEqual(list(json.loads(data)["payload"]), ["algorithm", "format", "passed", "runtime_ns", "source_code", "source_file", "tests_sha256", "total"])
        self.assertEqual(payload["passed"], 2)
        self.assertEqual(payload["total"], 2)
        self.assertIs(type(payload["runtime_ns"]), int)
        self.assertGreaterEqual(payload["runtime_ns"], 100_000_000)
        self.assertEqual(payload["algorithm"], "ECDSA-P256-SHA256")
        changes = {"source_code": "print('forged')", "passed": 1, "total": 100, "runtime_ns": 0}
        for field, value in changes.items():
            with self.subTest(field=field):
                envelope = json.loads(data)
                altered = dict(payload)
                altered[field] = value
                envelope["payload"] = altered
                with self.assertRaises(InvalidSignature):
                    verify_certificate(json.dumps(envelope), self.public.read_bytes())

    def test_source_change_between_cases_prevents_certificate(self):
        script = ("from pathlib import Path; import sys; "
                  "Path(__file__).write_text('print(0)'); "
                  "print(sum(map(int, sys.stdin.read().split())))")
        result = self.run_validator(script)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Source changed during validation", result.stdout)
        self.assertFalse((self.folder / "certificate.json").exists())

    def test_source_change_in_last_case_prevents_certificate(self):
        data = json.dumps([{"id": "one", "input": "2 3", "expected": "5"}]).encode()
        self.encrypted.write_bytes(encrypt(data, self.secret.read_bytes()))
        result = self.run_validator("from pathlib import Path; Path(__file__).write_text('print(0)'); print(5)")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Source changed during validation", result.stderr)
        self.assertFalse((self.folder / "certificate.json").exists())

    def test_signed_source_preserves_script_context(self):
        (self.folder / "local_helper.py").write_text("value = 5")
        result = self.run_validator(
            "import sys, local_helper; from pathlib import Path; "
            "assert __name__ == '__main__'; "
            "assert Path(__file__).name == 'hello.py'; "
            "assert sys.argv == [__file__]; "
            "print(sum(map(int, sys.stdin.read().split())))")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def verify_cli(self, *extra):
        return subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts/crypto_testcases.py"),
            "verify", "--input", str(self.folder / "certificate.json"),
            "--public-key", str(self.public), *extra], capture_output=True, encoding="utf-8")

    def test_testcase_hash_matches_and_detects_changes(self):
        self.assertEqual(self.run_validator().returncode, 0)
        data = (self.folder / "certificate.json").read_bytes()
        payload = verify_certificate(data, self.public.read_bytes())
        self.assertEqual(payload["tests_sha256"], hashlib.sha256(self.data).hexdigest())
        plain = self.folder / "plain.json"
        plain.write_bytes(self.data)
        result = self.verify_cli("--testcases", str(plain))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SHA-256 matches", result.stdout)
        # Even whitespace changes in the original plaintext change its byte hash.
        plain.write_bytes(self.data + b" ")
        result = self.verify_cli("--testcases", str(plain))
        self.assertEqual(result.returncode, 2)
        self.assertIn("SHA-256 mismatch", result.stderr)
        envelope = json.loads(data)
        payload["tests_sha256"] = "0" * 64
        envelope["payload"] = payload
        (self.folder / "certificate.json").write_text(json.dumps(envelope))
        result = self.verify_cli("--testcases", str(self.folder / "missing.enc"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("Invalid certificate signature", result.stderr)

    def test_testcase_hash_uses_loaded_bytes_not_file_after_run(self):
        original = self.encrypted.read_bytes()
        script = ("from pathlib import Path; import sys; "
                  f"Path({str(self.encrypted)!r}).write_bytes(b'changed'); "
                  "print(sum(map(int, sys.stdin.read().split())))")
        result = self.run_validator(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = verify_certificate((self.folder / "certificate.json").read_bytes(), self.public.read_bytes())
        self.assertEqual(payload["tests_sha256"], hashlib.sha256(self.data).hexdigest())
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            verify_testcases(payload, self.encrypted)

    def test_legacy_certificate_cannot_claim_testcase_match(self):
        with self.assertRaisesRegex(ValueError, "no valid tests_sha256"):
            verify_testcases({"format": "validator-certificate-v2"}, self.encrypted)

    def test_plaintext_pair_hash(self):
        self.assertEqual(self.run_validator().returncode, 0)
        certificate = self.folder / "certificate.json"
        certificate.unlink()
        inp, expected = self.folder / "input.txt", self.folder / "expected.txt"
        inp.write_bytes(b"\xef\xbb\xbf2 3\r\n")
        expected.write_bytes(b"5\r\n")
        cli = self.folder / ("validator.exe" if os.name == "nt" else "validator")
        result = subprocess.run([str(cli), "--input", str(inp), "--expected", str(expected),
            "--python", sys.executable, "--certificate", str(certificate), "--private-key", str(self.private)],
            capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.verify_cli("--test-input", str(inp), "--test-expected", str(expected))
        self.assertEqual(result.returncode, 0, result.stderr)
        expected.write_bytes(b"6\r\n")
        result = self.verify_cli("--test-input", str(inp), "--test-expected", str(expected))
        self.assertEqual(result.returncode, 2)
        self.assertIn("SHA-256 mismatch", result.stderr)

    def test_v3_reindent_and_key_order_do_not_change_signature(self):
        self.assertEqual(self.run_validator().returncode, 0)
        data = (self.folder / "certificate.json").read_bytes()
        envelope = json.loads(data)
        self.assertIsInstance(envelope["payload"], dict)
        envelope["payload"] = dict(reversed(list(envelope["payload"].items())))
        for indent in (None, 4, "\t"):
            reformatted = json.dumps(envelope, indent=indent, ensure_ascii=True)
            self.assertTrue(verify_certificate(reformatted, self.public.read_bytes())["passed"])
        envelope["payload"]["passed"] = False
        with self.assertRaises(InvalidSignature):
            verify_certificate(json.dumps(envelope), self.public.read_bytes())

    def test_legacy_v2_string_signature_still_verifies(self):
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = serialization.load_pem_private_key(self.private.read_bytes(), password=None)
        payload = '{"format":"validator-certificate-v2", "passed":true}'
        signature = key.sign(payload.encode(), ec.ECDSA(hashes.SHA256())).hex()
        self.assertTrue(verify_certificate(json.dumps({"payload": payload, "signature": signature}),
                                           self.public.read_bytes())["passed"])

    def test_legacy_v3_and_v4_pass_semantics(self):
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = serialization.load_pem_private_key(self.private.read_bytes(), password=None)
        legacy = {"format": "validator-certificate-v3", "passed": True}
        signature = key.sign(canonical_json(legacy), ec.ECDSA(hashes.SHA256())).hex()
        self.assertTrue(certificate_passed(verify_certificate(json.dumps({"payload": legacy, "signature": signature}), self.public.read_bytes())))
        self.assertEqual(self.run_validator().returncode, 0)
        envelope = json.loads((self.folder / "certificate.json").read_bytes())
        envelope["payload"]["passed"] = 1
        envelope["signature"] = key.sign(canonical_json(envelope["payload"]), ec.ECDSA(hashes.SHA256())).hex()
        payload = verify_certificate(json.dumps(envelope), self.public.read_bytes())
        self.assertFalse(certificate_passed(payload))
        (self.folder / "certificate.json").write_text(json.dumps(envelope))
        self.assertIn("result: FAIL", self.verify_cli().stdout)

    def test_explicit_missing_signing_key_does_not_fall_back(self):
        self.private.unlink()
        self.assertEqual(self.run_validator().returncode, 2)

    def test_failure_does_not_load_signing_key(self):
        self.private.unlink()
        result = self.run_validator("print(0)")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse((self.folder / "certificate.json").exists())

    def test_runtime_error_does_not_create_certificate(self):
        result = self.run_validator("raise RuntimeError('broken')")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse((self.folder / "certificate.json").exists())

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
        self.assertFalse((self.folder / "certificate.json").exists())


if __name__ == "__main__":
    unittest.main()

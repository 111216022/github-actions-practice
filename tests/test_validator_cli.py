import os
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.crypto_testcases import encrypt, embedded_secret, verify_certificate
from tests.validator_fixture import fixture_validator



CLI = Path(__file__).resolve().parents[1] / ("validator.exe" if os.name == "nt" else "validator")


class ValidatorCliTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="validator test ")
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.input = self.folder / "input data.txt"
        self.expected = self.folder / "expected output.txt"
        self.project = self.folder / "\u4e2d\u6587 project files"
        self.project.mkdir()
        for name in (CLI.name, "hello.py"):
            # 保留 Linux 執行權限；copyfile 只複製內容，會讓 runner 無法啟動 validator。
            shutil.copy2(CLI.parent / name, self.project / name)
        self.script = self.project / "hello.py"
        self.input.write_text("2 3\n", encoding="utf-8")
        self.expected.write_text("5\n", encoding="utf-8")

    def run_cli(self, *extra):
        encrypted = self.project / "testcases.json.enc"
        data = json.dumps([{"id": "case", "input": self.input.read_bytes().decode("utf-8-sig"),
                            "expected": self.expected.read_bytes().decode("utf-8-sig")}]).encode()
        shutil.copy2(fixture_validator(data), self.project / CLI.name)
        encrypted.write_bytes(encrypt(data, embedded_secret(CLI.parent / "validator.cpp")))
        (self.project / "certificate.json").unlink(missing_ok=True)
        return subprocess.run(
            [str(self.project / CLI.name), *extra],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", timeout=15, cwd=self.folder,
        )

    def test_pass_reads_files_with_spaces_in_paths(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PASS", result.stdout)
        self.assertIn("實際輸出", result.stdout)
        self.assertIn("\n5\n", result.stdout)

    def test_wrong_answer_prints_actual_and_expected(self):
        self.expected.write_text("6\n", encoding="utf-8")
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL", result.stdout)
        self.assertIn("第 1 行", result.stdout)
        self.assertIn("\n5\n", result.stdout)
        self.assertIn("\n6\n", result.stdout)

    def test_missing_hello_is_usage_error(self):
        self.script.rename(self.project / "renamed.py")
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("Cannot find hello.py", result.stderr)

    def test_uses_hello_next_to_validator_instead_of_current_directory(self):
        (self.folder / "hello.py").write_text("raise RuntimeError('wrong script')", encoding="utf-8")
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_syntax_error_in_hello_is_validation_failure(self):
        self.script.write_text("def broken(\n", encoding="utf-8")
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("SyntaxError", result.stdout)

    def test_utf8_bom_files(self):
        self.input.write_text("2 3\n", encoding="utf-8-sig")
        self.expected.write_text("5\n", encoding="utf-8-sig")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_reading_preserves_input_line_endings_and_trailing_whitespace(self):
        self.input.write_bytes(b"2 3\r\n \r\n")
        self.script.write_text("import sys; sys.stdout.buffer.write(sys.stdin.buffer.read().hex().encode())", encoding="utf-8")
        self.expected.write_text(self.input.read_bytes().hex(), encoding="utf-8")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_runtime_failure_reports_stderr(self):
        self.script.write_text(
            "import sys; print('problem', file=sys.stderr); sys.exit(7)", encoding="utf-8",
        )  # 結束上方多行函式呼叫的參數列表。
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL", result.stdout)
        self.assertIn("結束代碼 7", result.stdout)
        self.assertIn("problem", result.stdout)

    def test_timeout_returns_failure(self):
        self.script.write_text("import time; time.sleep(10)", encoding="utf-8")
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("逾時", result.stdout)

    def test_hello_reads_utf8_input_and_prints_utf8_output(self):
        self.script.write_text("import sys; print(sys.stdin.read(), end='')", encoding="utf-8")
        self.input.write_text("你好，測資！\n", encoding="utf-8")
        self.expected.write_text("你好，測資！\n", encoding="utf-8")
        self.assertEqual(self.run_cli().returncode, 0)


    def test_output_rules(self):
        cases = [
            (b"a\r\nb\r\n", "a\nb", 0),
            (b"5 \n", "5", 1),
            (b"5\n\n", "5\n", 1),
            (b"", "", 0),
            (b"\xff", "\ufffd", 1),
        ]
        for actual, expected, code in cases:
            with self.subTest(actual=actual):
                self.script.write_text(f"import sys; sys.stdout.buffer.write({actual!r})", encoding="utf-8")
                self.expected.write_text(expected, encoding="utf-8")
                result = self.run_cli()
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)

    def test_timeout_preserves_partial_output(self):
        self.script.write_text("import time; print('started', flush=True); time.sleep(10)", encoding="utf-8")
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("started", result.stdout)

    def test_large_streams_do_not_deadlock(self):
        text = "x" * 200000
        self.input.write_text(text, encoding="utf-8")
        self.expected.write_text(text, encoding="utf-8")
        self.script.write_text("import sys; sys.stderr.write('z' * 200000); sys.stdout.write(sys.stdin.read())", encoding="utf-8")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_child_working_directory(self):
        (self.project / "local.txt").write_text("5", encoding="utf-8")
        self.script.write_text("print(open('local.txt').read())", encoding="utf-8")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_unicode_paths(self):
        self.input = self.folder / "輸入測資.txt"
        self.expected = self.folder / "正確答案.txt"
        self.input.write_text("2 3\n", encoding="utf-8")
        self.expected.write_text("5\n", encoding="utf-8")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_command_line_arguments_are_rejected_before_execution(self):
        self.script.write_text("print('MUST NOT EXECUTE')", encoding="utf-8")
        for args in [("--help",), ("-h",), ("--testcases", "other.enc"),
                     ("--input", "input.txt", "--expected", "output.txt"),
                     ("--python", "python"), ("--timeout=1",),
                     ("--certificate", "result.json"), ("--private-key", "key.pem"),
                     ("--secret-key", "key.hex"), ("anything",)]:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("does not accept command-line arguments", result.stderr)
                self.assertNotIn("MUST NOT EXECUTE", result.stdout)
                self.assertFalse((self.project / "certificate.json").exists())

    def test_certificate_is_created_next_to_executable_and_overwritten_on_success(self):
        (self.folder / "testcases.json.enc").write_bytes(b"wrong testcase file")
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        certificate = self.project / "certificate.json"
        original = certificate.read_bytes()
        payload = verify_certificate(original, (CLI.parent / "keys/public_key.pem").read_bytes())
        self.assertEqual(payload["passed"], 1)
        self.assertEqual(payload["total"], 1)
        self.assertFalse((self.folder / "certificate.json").exists())
        self.script.write_text("print(5)\n", encoding="utf-8")
        certificate.write_bytes(original + b" " * 10000)
        result = subprocess.run([str(self.project / CLI.name)], cwd=self.folder,
                                capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Certificate written", result.stdout)
        updated = certificate.read_bytes()
        self.assertLess(len(updated), len(original) + 10000)
        payload = verify_certificate(updated, (CLI.parent / "keys/public_key.pem").read_bytes())
        self.assertEqual(payload["source_code"], self.script.read_bytes().decode("utf-8"))
        self.assertEqual(payload["passed"], 1)

        self.script.write_text("print(6)\n", encoding="utf-8")
        result = subprocess.run([str(self.project / CLI.name)], cwd=self.folder,
                                capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertFalse(certificate.exists())


if __name__ == "__main__":
    unittest.main()

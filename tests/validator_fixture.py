"""Compile isolated validators pinned to explicit test fixtures, cached per suite.

Production security tests use the unmodified root executable instead. No runtime
override or test-only bypass is added to the validator.
"""

import atexit
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from scripts.crypto_testcases import pin_tests_sha256


ROOT = Path(__file__).resolve().parents[1]
_directory = tempfile.TemporaryDirectory(prefix="pinned validator fixtures ")
atexit.register(_directory.cleanup)
_cache = {}


def fixture_validator(data):
    digest = hashlib.sha256(data).hexdigest()
    if digest in _cache:
        return _cache[digest]
    folder = Path(_directory.name) / digest
    folder.mkdir()
    source = folder / "validator.cpp"
    source.write_bytes(pin_tests_sha256((ROOT / "validator.cpp").read_bytes(), data))
    shutil.copy2(ROOT / "testcase_crypto.hpp", folder / "testcase_crypto.hpp")
    compiler = os.environ.get("CXX") or shutil.which("g++")
    if compiler is None and os.name == "nt":
        compiler = "C:/msys64/ucrt64/bin/g++.exe"
    if compiler is None:
        raise RuntimeError("Fixture tests require g++ or CXX")
    binary = folder / ("validator.exe" if os.name == "nt" else "validator")
    command = [compiler, "-std=c++17", "-O0", str(source), "-o", str(binary), "-lcrypto"]
    if os.name == "nt":
        command += ["-static", "-lws2_32", "-lgdi32", "-lcrypt32"]
    env = os.environ.copy()
    env["PATH"] = str(Path(compiler).resolve().parent) + os.pathsep + env.get("PATH", "")
    result = subprocess.run(command, capture_output=True, timeout=120, env=env)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
    _cache[digest] = binary
    return binary

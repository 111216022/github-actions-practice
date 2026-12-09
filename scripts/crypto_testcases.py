"""AES-256-GCM testcase encryption and ECDSA P-256 certificate verification."""

import re
import math
import hashlib
import hmac
import argparse
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag, InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


MAGIC = b"TESTCASES-ENC-v2\x00"
TRUSTED_HASH_PATTERN = re.compile(
    rb'(static const char TRUSTED_TESTS_SHA256\[\] = ")([0-9a-f]{64})(";)'
)


def embedded_tests_sha256(source):
    matches = list(TRUSTED_HASH_PATTERN.finditer(source))
    if len(matches) != 1:
        raise ValueError("Expected exactly one valid TRUSTED_TESTS_SHA256 in validator source")
    return matches[0].group(2).decode("ascii")


def pin_tests_sha256(source, data):
    """Update only the trusted hash, preserving all other source bytes/newlines."""
    embedded_tests_sha256(source)
    digest = hashlib.sha256(data).hexdigest().encode("ascii")
    return TRUSTED_HASH_PATTERN.sub(lambda m: m.group(1) + digest + m.group(3), source)


def validate_cases(data):
    cases = json.loads(data.decode("utf-8-sig"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("Testcases must be a nonempty JSON array")
    ids = set()
    for case in cases:
        if not isinstance(case, dict) or any(
            not isinstance(case.get(field), str) for field in ("id", "input", "expected")
        ):
            raise ValueError("Each testcase needs string id, input and expected")
        if not case["id"] or case["id"] in ids:
            raise ValueError("Testcase ids must be nonempty and unique")
        ids.add(case["id"])
        for field in ("id", "input", "expected"):
            case[field].encode("utf-8")
    return cases


def aes_key(data):
    text = data.decode("ascii").strip()
    if len(text) != 64 or any(c not in "0123456789abcdefABCDEF" for c in text):
        raise ValueError("AES key must contain exactly 64 hexadecimal characters")
    return bytes.fromhex(text)


def embedded_secret(source):
    text = source.read_text(encoding="utf-8")
    shares = []
    for suffix in ("DATA", "MASK"):
        matches = re.findall(
            rf'static const volatile unsigned char EMBEDDED_AES_KEY_{suffix}\[\] = \{{([^}}]+)\}};',
            text,
        )
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one EMBEDDED_AES_KEY_{suffix} in validator source")
        tokens = matches[0].strip().rstrip(",").split(",")
        if len(tokens) != 64 or any(not re.fullmatch(r"\s*0x[0-9a-fA-F]{2}\s*", t) for t in tokens):
            raise ValueError("Invalid embedded AES key share")
        shares.append(bytes(int(t.strip(), 16) for t in tokens))
    secret = bytes(a ^ b for a, b in zip(*shares))
    aes_key(secret)  # Validate the decoded format before encryption.
    return secret


def generate_secret(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(os.urandom(32).hex() + "\n")


def check_key(key, private=False):
    kind = ec.EllipticCurvePrivateKey if private else ec.EllipticCurvePublicKey
    if not isinstance(key, kind) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Expected a P-256 EC key")
    return key


def generate_keys(private_path, public_path):
    if private_path.resolve() == public_path.resolve():
        raise ValueError("Public and private key paths must differ")
    if private_path.exists() or public_path.exists():
        raise ValueError("Key files already exist; refusing to overwrite")
    key = ec.generate_private_key(ec.SECP256R1())
    private_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation and owner-only permissions on POSIX; Windows uses directory ACLs.
    fd = os.open(private_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(key.private_bytes(serialization.Encoding.PEM,
                                      serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    with public_path.open("xb") as stream:
        stream.write(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo))


def encrypt(data, secret):
    validate_cases(data)
    key = aes_key(secret)
    nonce = os.urandom(12)
    header = MAGIC + nonce
    return header + AESGCM(key).encrypt(nonce, data, header)


def decrypt(data, secret):
    header_size = len(MAGIC) + 12
    if not data.startswith(MAGIC) or len(data) < header_size + 16:
        raise ValueError("Invalid encrypted testcase format/version (expected AES v2)")
    plain = AESGCM(aes_key(secret)).decrypt(data[len(MAGIC):header_size],
                                           data[header_size:], data[:header_size])
    validate_cases(plain)
    return plain


def canonical_json(value):
    """Project canonical JSON v1; returns the exact UTF-8 bytes signed by v3."""
    if isinstance(value, dict):
        return b"{" + b",".join(canonical_json(k) + b":" + canonical_json(value[k]) for k in sorted(value)) + b"}"
    if isinstance(value, list):
        return b"[" + b",".join(canonical_json(item) for item in value) + b"]"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, int) and abs(value) > 9007199254740991:
            raise ValueError("Unsupported canonical JSON integer")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Unsupported canonical JSON number")
        if number == 0:
            return b"0"
        mantissa, exponent = format(number, ".16e").split("e")
        return (mantissa + "e" + str(int(exponent))).encode("ascii")
    if isinstance(value, str):
        value.encode("utf-8")  # Reject lone surrogates.
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def verify_certificate(data, public_pem):
    envelope = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
        raise ValueError("Invalid certificate envelope")
    public = check_key(serialization.load_pem_public_key(public_pem))
    payload = envelope["payload"]
    if isinstance(payload, dict):
        if payload.get("format") not in {"validator-certificate-v3", "validator-certificate-v4"}:
            raise ValueError("Unsupported object certificate version")
        signed = canonical_json(payload)
    elif isinstance(payload, str):
        signed = payload.encode("utf-8")
    else:
        raise ValueError("Invalid certificate payload")
    public.verify(bytes.fromhex(envelope["signature"]), signed, ec.ECDSA(hashes.SHA256()))
    if isinstance(payload, str):
        payload = json.loads(payload, object_pairs_hook=unique_object)
        if not isinstance(payload, dict) or payload.get("format") not in {"validator-certificate-v1", "validator-certificate-v2"}:
            raise ValueError("Unsupported certificate version")
    if payload.get("format") == "validator-certificate-v4":
        fields = {"algorithm", "format", "passed", "runtime_ns", "source_code", "source_file", "tests_sha256", "total"}
        if set(payload) != fields or payload["algorithm"] != "ECDSA-P256-SHA256":
            raise ValueError("Invalid v4 certificate schema/algorithm")
        if any(type(payload[k]) is not int for k in ("passed", "total", "runtime_ns")):
            raise ValueError("v4 counts and runtime_ns must be integers")
        if not (0 <= payload["passed"] <= payload["total"] and payload["total"] > 0 and payload["runtime_ns"] >= 0):
            raise ValueError("Invalid v4 counts or runtime")
        if not all(isinstance(payload[k], str) for k in ("source_code", "source_file", "tests_sha256")):
            raise ValueError("Invalid v4 string fields")
    return payload


def certificate_passed(payload):
    if payload.get("format") == "validator-certificate-v4":
        return payload["passed"] == payload["total"]
    return payload["passed"]


def verify_testcases(payload, testcases=None, test_input=None, test_expected=None):
    """Compare files only after verify_certificate has authenticated the payload."""
    recorded = payload.get("tests_sha256")
    if not isinstance(recorded, str) or len(recorded) != 64 or any(c not in "0123456789abcdef" for c in recorded):
        raise ValueError("Certificate has no valid tests_sha256; rerun validator to create a new certificate")
    if payload.get("format") == "validator-certificate-v4":
        if testcases is not None:
            if test_input is not None or test_expected is not None:
                raise ValueError("--testcases cannot be combined with --test-input/--test-expected")
            data = testcases.read_bytes()  # Exact original plaintext JSON bytes, including BOM/whitespace.
        else:
            if test_input is None or test_expected is None:
                raise ValueError("Provide plaintext --testcases or both --test-input and --test-expected")
            parts = [p.read_bytes().decode("utf-8-sig") for p in (test_input, test_expected)]
            data = canonical_json([{"id": "", "input": parts[0], "expected": parts[1]}])
        if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), recorded):
            raise ValueError("Testcases SHA-256 mismatch: supplied plaintext testcases differ from recorded testcases")
        return
    if testcases is not None:
        if test_input is not None or test_expected is not None:
            raise ValueError("--testcases cannot be combined with --test-input/--test-expected")
        if payload.get("tests_hash_scope") != "encrypted-file-v1":
            raise ValueError("Certificate requires --test-input and --test-expected")
        data = testcases.read_bytes()
    else:
        if test_input is None or test_expected is None:
            raise ValueError("Provide --testcases or both --test-input and --test-expected")
        if payload.get("tests_hash_scope") != "input-expected-utf8-v1":
            raise ValueError("Certificate requires the encrypted --testcases file")
        parts = [path.read_bytes().decode("utf-8-sig").encode("utf-8") for path in (test_input, test_expected)]
        data = b"".join(str(len(part)).encode("ascii") + b":" + part for part in parts)
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), recorded):
        raise ValueError("Testcases SHA-256 mismatch: supplied testcases differ from the recorded testcases")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    keygen = commands.add_parser("keygen")
    keygen.add_argument("--private-key", type=Path, default=Path("keys/private_key.pem"))
    keygen.add_argument("--public-key", type=Path, default=Path("keys/public_key.pem"))
    secretgen = commands.add_parser("secret-keygen")
    secretgen.add_argument("--secret-key", type=Path, default=Path("keys/secret_key.hex"))
    verify = commands.add_parser("verify")
    verify.add_argument("--input", type=Path, required=True)
    verify.add_argument("--public-key", type=Path, required=True)
    verify.add_argument("--testcases", type=Path, help="Compare plaintext JSON for v4; encrypted testcase file for v2/v3")
    verify.add_argument("--test-input", type=Path)
    verify.add_argument("--test-expected", type=Path)
    for name, key in (("encrypt", "secret"), ("decrypt", "secret")):
        command = commands.add_parser(name)
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        keys = command.add_mutually_exclusive_group(required=True)
        keys.add_argument(f"--{key}-key", type=Path)
        keys.add_argument("--validator-source", type=Path, help="Use the AES key embedded in validator.cpp")
        if name == "encrypt":
            command.add_argument("--pin-tests-sha256", action="store_true",
                                 help="Approve these plaintext bytes in --validator-source; rebuild validator afterwards")
    try:
        args = parser.parse_args()
        if args.command == "keygen":
            generate_keys(args.private_key, args.public_key)
        elif args.command == "secret-keygen":
            generate_secret(args.secret_key)
        elif args.command == "verify":
            payload = verify_certificate(args.input.read_bytes(), args.public_key.read_bytes())
            if any(path is not None for path in (args.testcases, args.test_input, args.test_expected)):
                verify_testcases(payload, args.testcases, args.test_input, args.test_expected)
                print("Testcases SHA-256 matches the signed certificate")
            else:
                print("Testcases not checked (no testcase files supplied)")
            print("Signature valid; result: " + ("PASS" if certificate_passed(payload) else "FAIL"))
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            key_path = args.secret_key or args.validator_source
            if args.output.resolve() in (args.input.resolve(), key_path.resolve()):
                raise ValueError("Output must not overwrite the input or key")
            pin = getattr(args, "pin_tests_sha256", False)
            if pin and args.validator_source is None:
                raise ValueError("--pin-tests-sha256 requires --validator-source")
            if pin and args.input.resolve() == args.validator_source.resolve():
                raise ValueError("Validator source must not overwrite the input")
            transform = encrypt if args.command == "encrypt" else decrypt
            secret = args.secret_key.read_bytes() if args.secret_key else embedded_secret(args.validator_source)
            plain = args.input.read_bytes()
            data = transform(plain, secret)
            updated_source = None
            if args.command == "encrypt" and args.validator_source is not None:
                source = args.validator_source.read_bytes()
                if pin:
                    updated_source = pin_tests_sha256(source, plain)
                elif not hmac.compare_digest(embedded_tests_sha256(source), hashlib.sha256(plain).hexdigest()):
                    raise ValueError("Testcases SHA-256 mismatch: use --pin-tests-sha256 only for an approved testcase update, then rebuild validator")
            args.output.write_bytes(data)
            if updated_source is not None:
                args.validator_source.write_bytes(updated_source)
                print("Pinned plaintext tests_sha256: " + hashlib.sha256(plain).hexdigest())
                print("Rebuild validator before distributing or running the updated testcases")
    except InvalidSignature:
        parser.exit(2, "error: Invalid certificate signature\n")
    except InvalidTag:
        parser.exit(2, "error: Decryption failed: wrong key or modified ciphertext\n")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    main()

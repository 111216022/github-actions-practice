"""AES-256-GCM testcase encryption and ECDSA P-256 certificate verification."""

import argparse
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag, InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


MAGIC = b"TESTCASES-ENC-v2\x00"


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


def verify_certificate(data, public_pem):
    envelope = json.loads(data)
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
        raise ValueError("Invalid certificate envelope")
    public = check_key(serialization.load_pem_public_key(public_pem))
    public.verify(bytes.fromhex(envelope["signature"]), envelope["payload"].encode("utf-8"),
                  ec.ECDSA(hashes.SHA256()))
    payload = json.loads(envelope["payload"])
    if payload.get("format") != "validator-certificate-v1":
        raise ValueError("Unsupported certificate version")
    return payload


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
    for name, key in (("encrypt", "secret"), ("decrypt", "secret")):
        command = commands.add_parser(name)
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument(f"--{key}-key", type=Path, required=True)
    try:
        args = parser.parse_args()
        if args.command == "keygen":
            generate_keys(args.private_key, args.public_key)
        elif args.command == "secret-keygen":
            generate_secret(args.secret_key)
        elif args.command == "verify":
            payload = verify_certificate(args.input.read_bytes(), args.public_key.read_bytes())
            print("Signature valid; result: " + ("PASS" if payload["passed"] else "FAIL"))
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            key_path = args.secret_key
            if args.output.resolve() in (args.input.resolve(), key_path.resolve()):
                raise ValueError("Output must not overwrite the input or key")
            transform = encrypt if args.command == "encrypt" else decrypt
            data = transform(args.input.read_bytes(), key_path.read_bytes())
            args.output.write_bytes(data)
    except InvalidSignature:
        parser.exit(2, "error: Invalid certificate signature\n")
    except InvalidTag:
        parser.exit(2, "error: Decryption failed: wrong key or modified ciphertext\n")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    main()

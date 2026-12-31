#!/usr/bin/env python3
"""Generate the key pairs Credential Manager signs Fabric tokens with.

    python scripts/generate_jwt_keys.py            # RSA and ML-DSA-65 pairs in ./jwt
    python scripts/generate_jwt_keys.py --pq-only  # add a post-quantum pair to an existing deployment

Writes private.pem / public.pem (RSA) and pq-private.pem / pq-public.pem
(ML-DSA) and prints the [jwt] settings that go with them. A pair that already
exists is left alone: replacing a signing key invalidates every token signed
with it. These are token signing keys only; do not reuse the TLS key.
"""
import argparse
import getpass
import os
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
from fabric_cm.credmgr.token import mldsa  # noqa: E402
from fabric_cm.credmgr.token.signing_keys import MIN_RSA_KEY_BITS, rsa_thumbprint  # noqa: E402

PQ_KEY_TYPES = {alg: types[0] for alg, types in mldsa._KEY_TYPES.items()}


def write_pair(directory: str, private_name: str, public_name: str, key, pass_phrase: str) -> bool:
    private_path = os.path.join(directory, private_name)
    public_path = os.path.join(directory, public_name)
    if os.path.exists(private_path) or os.path.exists(public_path):
        return False
    encryption = serialization.BestAvailableEncryption(pass_phrase.encode("utf-8")) if pass_phrase \
        else serialization.NoEncryption()
    # Create the private key unreadable to others from the start, not chmod it afterwards.
    with os.fdopen(os.open(private_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as fh:
        fh.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption))
    with open(public_path, "wb") as fh:
        fh.write(key.public_key().public_bytes(serialization.Encoding.PEM,
                                               serialization.PublicFormat.SubjectPublicKeyInfo))
    return True


def load_public(path: str):
    with open(path, "rb") as fh:
        return serialization.load_pem_public_key(fh.read())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="jwt", help="directory to write the keys to (default: ./jwt)")
    parser.add_argument("--pq-only", action="store_true", help="generate only the post-quantum pair")
    parser.add_argument("--pq-algorithm", default="ML-DSA-65", choices=sorted(mldsa.ALGORITHMS),
                        help="ML-DSA parameter set (default: ML-DSA-65, NIST security category 3)")
    parser.add_argument("--rsa-bits", type=int, default=3072,
                        help=f"RSA modulus size (default: 3072, minimum: {MIN_RSA_KEY_BITS})")
    parser.add_argument("--encrypt", action="store_true",
                        help="prompt for a pass phrase and encrypt the private keys with it")
    args = parser.parse_args(argv)

    if args.rsa_bits < MIN_RSA_KEY_BITS:
        parser.error(f"--rsa-bits must be at least {MIN_RSA_KEY_BITS}; verifiers refuse shorter RSA keys")

    if not mldsa.is_supported():
        print("ML-DSA is not available: cryptography >= 48 is required.", file=sys.stderr)
        return 1

    pass_phrase = None
    if args.encrypt:
        pass_phrase = getpass.getpass("Pass phrase for the private keys: ")
        if not pass_phrase or pass_phrase != getpass.getpass("Again: "):
            print("Pass phrases are empty or do not match.", file=sys.stderr)
            return 1

    os.makedirs(args.out, mode=0o700, exist_ok=True)
    settings = []

    if not args.pq_only:
        key = rsa.generate_private_key(public_exponent=65537, key_size=args.rsa_bits)
        created = write_pair(args.out, "private.pem", "public.pem", key, pass_phrase)
        print(f"RSA pair: {'written' if created else 'already present, left unchanged'}")
        # The kid Credential Manager derives when jwt-public-key-kid is left blank
        rsa_public = load_public(os.path.join(args.out, "public.pem"))
        settings += ["jwt-public-key = /etc/credmgr/public.pem",
                     f"jwt-public-key-kid = {rsa_thumbprint(rsa_public)}",
                     "jwt-private-key = /etc/credmgr/private.pem"]
        if not created:
            print("The RSA pair was already there. If it is already signing tokens, keep the "
                  "jwt-public-key-kid it is published under, not the one printed below.")

    created = write_pair(args.out, "pq-private.pem", "pq-public.pem",
                         PQ_KEY_TYPES[args.pq_algorithm].generate(), pass_phrase)
    print(f"Post-quantum pair: {'written' if created else 'already present, left unchanged'}")
    pq_public = load_public(os.path.join(args.out, "pq-public.pem"))
    pq_algorithm = mldsa.algorithm_for_key(pq_public)
    if pq_algorithm is None:
        print(f"{args.out}/pq-public.pem is not an ML-DSA key.", file=sys.stderr)
        return 1
    settings += ["jwt-pq-public-key = /etc/credmgr/pq-public.pem",
                 f"jwt-pq-public-key-kid = {mldsa.thumbprint(mldsa.to_jwk(pq_public))}",
                 "jwt-pq-private-key = /etc/credmgr/pq-private.pem",
                 f"# jwt-algorithm = {pq_algorithm}   (only after every token consumer can verify it)"]

    print(f"\nKeys are in {os.path.abspath(args.out)}. Settings for the [jwt] section:\n")
    print("\n".join(settings))
    if pass_phrase:
        print("\nSet jwt-pass-phrase / jwt-pq-pass-phrase to the pass phrase you entered.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

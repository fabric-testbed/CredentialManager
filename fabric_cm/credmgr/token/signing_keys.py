#!/usr/bin/env python3
# MIT License
#
# Copyright (c) 2020 FABRIC Testbed
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
#
# Author Komal Thareja (kthare10@renci.org)
"""
The keys Fabric tokens are signed with.

There is always an RSA key. A post-quantum (ML-DSA) key is optional and moves
through three stages, each a config change and a restart:

1. Not configured. Tokens are RS256 and /certs lists the RSA key only.
2. ``jwt-pq-public-key`` set. The ML-DSA key is published in /certs next to the
   RSA key; tokens are still RS256. Do this only once every service validating
   Fabric tokens runs an fss_utils that understands AKP keys, because older
   releases fail on the first key they cannot parse as RSA.
3. ``jwt-algorithm`` set to the ML-DSA algorithm. New tokens are signed with
   the ML-DSA key. RS256 tokens already issued stay valid until they expire.

A signing key is replaced by configuring the new pair under a new kid and
listing the old public key in ``jwt-retired-public-keys``. A retired key is
published in /certs and verifies the tokens it signed, but never signs.
"""
import base64
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import cryptography
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fss_utils.jwt_manager import JWTManager, ValidateCode

from fabric_cm.credmgr.token import mldsa

RS256 = "RS256"
SUPPORTED_ALGORITHMS = (RS256,) + mldsa.ALGORITHMS

# Verifiers refuse RSA keys shorter than this, so tokens signed with one are worthless
MIN_RSA_KEY_BITS = 2048

# The kid config_template used to ship. A deployment that kept the line
# publishes a kid unrelated to its key, and shares it with every other
# deployment that did the same.
TEMPLATE_RSA_KID = "b415167211191e2e05b22b54b1d3b7667e764a747722185e722e52e146fe43aa"

LOG = logging.getLogger(__name__)


class SigningKeyError(Exception):
    """The signing keys are missing, unreadable or inconsistent."""


@dataclass(frozen=True)
class SigningKey:
    """A key tokens may carry in their kid, and the one algorithm it is good for."""
    kid: str
    alg: str
    jwk: dict
    public_key: Any
    private_key_file: Optional[str] = None
    pass_phrase: Optional[str] = None


class SigningKeySet:
    """Every key a Fabric token may be signed with, and the one new tokens use."""

    def __init__(self, *, keys: Dict[str, SigningKey], active_kid: str):
        self._keys = keys
        self.active = keys[active_kid]

    def get(self, kid: str) -> Optional[SigningKey]:
        return self._keys.get(kid)

    def jwks(self) -> dict:
        """The published key set. The RSA signing key is always listed first: some
        services verify against the first key in /certs rather than by kid.
        Any ML-DSA signing key follows, then the retired keys."""
        return {"keys": [key.jwk for key in self._keys.values()]}


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8 or 1, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def rsa_thumbprint(public_key: rsa.RSAPublicKey) -> str:
    """RFC 7638 thumbprint of an RSA public key: SHA-256 over its e, kty and n JWK members."""
    numbers = public_key.public_numbers()
    required = {"e": _b64url_uint(numbers.e), "kty": "RSA", "n": _b64url_uint(numbers.n)}
    canonical = json.dumps(required, sort_keys=True, separators=(",", ":"))
    return base64.urlsafe_b64encode(hashlib.sha256(canonical.encode("utf-8")).digest()).rstrip(b"=").decode("ascii")


def _load_public_key(public_key_file: str, *, setting: str) -> Any:
    try:
        with open(public_key_file, "rb") as fh:
            return serialization.load_pem_public_key(fh.read())
    except Exception as e:
        raise SigningKeyError(f"Unable to load the {setting} public key {public_key_file}: {e}")


def _rsa_jwk(*, public_key_file: str, kid: str) -> dict:
    code, jwk_or_exception = JWTManager.encode_jwk(key_file_name=public_key_file, kid=kid, alg=RS256)
    if code != ValidateCode.VALID:
        raise SigningKeyError(f"Failed to encode the RSA JWK from {public_key_file}: {jwk_or_exception}")
    return jwk_or_exception


def _rsa_key(*, public_key_file: str, kid: Optional[str], private_key_file: str,
             pass_phrase: Optional[str], logger: logging.Logger = LOG) -> SigningKey:
    public_key = _load_public_key(public_key_file, setting="jwt-public-key")
    if not isinstance(public_key, rsa.RSAPublicKey):
        raise SigningKeyError(f"jwt-public-key {public_key_file} is not an RSA public key")
    if public_key.key_size < MIN_RSA_KEY_BITS:
        raise SigningKeyError(f"jwt-public-key {public_key_file} is a {public_key.key_size}-bit RSA key; "
                              f"signing keys must be at least {MIN_RSA_KEY_BITS} bits")

    # A private key that does not match the published one would sign tokens
    # nobody can verify. Find that out now rather than from every consumer.
    try:
        with open(private_key_file, "rb") as fh:
            private_key = serialization.load_pem_private_key(
                fh.read(), password=pass_phrase.encode("utf-8") if pass_phrase else None)
    except Exception as e:
        raise SigningKeyError(f"Unable to load the RSA private key jwt-private-key {private_key_file}: {e}")
    if not isinstance(private_key, rsa.RSAPrivateKey) or \
            private_key.public_key().public_numbers() != public_key.public_numbers():
        raise SigningKeyError("jwt-private-key and jwt-public-key are not a pair")

    if kid == TEMPLATE_RSA_KID:
        # Not refused: tokens already issued name this kid, and changing it
        # would make every one of them unverifiable.
        logger.warning("jwt-public-key-kid is the value config_template used to ship, not one derived from this key. "
                    "Other deployments may publish the same kid for a different key. Leave it in place while "
                    "tokens signed under it are outstanding; give the next signing key its own kid "
                    "(leave jwt-public-key-kid blank to use the key's RFC 7638 thumbprint).")
    # An explicitly configured kid wins: outstanding tokens name it in their header
    kid = kid or rsa_thumbprint(public_key)

    jwk = _rsa_jwk(public_key_file=public_key_file, kid=kid)
    return SigningKey(kid=kid, alg=RS256, jwk=jwk, public_key=jwt.algorithms.RSAAlgorithm.from_jwk(jwk),
                      private_key_file=private_key_file, pass_phrase=pass_phrase)


def _retired_key(*, public_key_file: str, kid: Optional[str]) -> SigningKey:
    """A key that used to sign: published and used to verify, never to sign.
    It has no private key, and none is asked for."""
    public_key = _load_public_key(public_key_file, setting="retired")
    if isinstance(public_key, rsa.RSAPublicKey):
        kid = kid or rsa_thumbprint(public_key)
        jwk = _rsa_jwk(public_key_file=public_key_file, kid=kid)
        return SigningKey(kid=kid, alg=RS256, jwk=jwk, public_key=jwt.algorithms.RSAAlgorithm.from_jwk(jwk))

    alg = mldsa.algorithm_for_key(public_key)
    if alg is None:
        raise SigningKeyError(f"Retired key {public_key_file} is neither an RSA nor an ML-DSA public key")
    if not mldsa.is_supported():
        raise SigningKeyError(f"Retired key {public_key_file} is an ML-DSA key, but ML-DSA is not available with "
                              f"cryptography {cryptography.__version__} (needs >= 48 built against OpenSSL >= 3.5)")
    jwk = mldsa.to_jwk(public_key)
    kid = kid or mldsa.thumbprint(jwk)
    jwk.update({"kid": kid, "use": "sig"})
    return SigningKey(kid=kid, alg=alg, jwk=jwk, public_key=public_key)


def parse_retired_keys(value: Optional[str]) -> List[Tuple[Optional[str], str]]:
    """Split jwt-retired-public-keys into (kid, path) pairs.

    Entries are comma separated, each ``kid=path`` or just ``path``. The kid has
    to be the one the key was published under while it signed; without one the
    key's RFC 7638 thumbprint is used, which is right only if that was its kid.
    """
    entries = []
    for entry in (value or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        kid, separator, path = entry.partition("=")
        if not separator:
            kid, path = None, entry
        kid, path = (kid.strip() if kid is not None else None), path.strip()
        if not path or kid == "":
            raise SigningKeyError(f"Malformed jwt-retired-public-keys entry '{entry}'; expected kid=path or path")
        entries.append((kid, path))
    return entries


def _pq_key(*, public_key_file: str, kid: Optional[str], private_key_file: Optional[str],
            pass_phrase: Optional[str], must_sign: bool) -> SigningKey:
    if not mldsa.is_supported():
        raise SigningKeyError(f"A post-quantum key is configured, but ML-DSA is not available with cryptography "
                              f"{cryptography.__version__} (needs >= 48 built against OpenSSL >= 3.5)")

    try:
        with open(public_key_file, "rb") as fh:
            public_key = serialization.load_pem_public_key(fh.read())
    except Exception as e:
        raise SigningKeyError(f"Unable to load the post-quantum public key {public_key_file}: {e}")

    alg = mldsa.algorithm_for_key(public_key)
    if alg is None:
        raise SigningKeyError(f"{public_key_file} is not an ML-DSA public key")

    jwk = mldsa.to_jwk(public_key)
    kid = kid or mldsa.thumbprint(jwk)
    jwk.update({"kid": kid, "use": "sig"})

    if must_sign:
        # A private key that does not match the published one would sign tokens
        # nobody can verify. Find that out now rather than from every consumer.
        if not private_key_file:
            raise SigningKeyError("jwt-pq-private-key is required to sign tokens with the post-quantum key")
        try:
            with open(private_key_file, "rb") as fh:
                private_key = serialization.load_pem_private_key(
                    fh.read(), password=pass_phrase.encode("utf-8") if pass_phrase else None)
        except Exception as e:
            raise SigningKeyError(f"Unable to load the post-quantum private key {private_key_file}: {e}")
        if mldsa.algorithm_for_key(private_key) != alg or \
                private_key.public_key().public_bytes_raw() != public_key.public_bytes_raw():
            raise SigningKeyError("jwt-pq-private-key and jwt-pq-public-key are not a pair")

    return SigningKey(kid=kid, alg=alg, jwk=jwk, public_key=public_key,
                      private_key_file=private_key_file, pass_phrase=pass_phrase)


def load_signing_keys(config, logger: logging.Logger = LOG) -> SigningKeySet:
    """Build the key set from the [jwt] section. Raises SigningKeyError rather
    than start with keys that would issue tokens no one can validate."""
    algorithm = config.get_jwt_algorithm()
    if algorithm not in SUPPORTED_ALGORITHMS:
        raise SigningKeyError(f"Unsupported jwt-algorithm '{algorithm}'; "
                              f"expected one of {', '.join(SUPPORTED_ALGORITHMS)}")

    rsa = _rsa_key(public_key_file=config.get_jwt_public_key(), kid=config.get_jwt_public_key_kid(),
                   private_key_file=config.get_jwt_private_key(),
                   pass_phrase=config.get_jwt_private_key_pass_phrase(), logger=logger)
    keys = {rsa.kid: rsa}
    active_kid = rsa.kid

    pq_public_key_file = config.get_jwt_pq_public_key()
    if algorithm != RS256 and not pq_public_key_file:
        raise SigningKeyError(f"jwt-algorithm is {algorithm} but jwt-pq-public-key is not set")

    if pq_public_key_file:
        pq = _pq_key(public_key_file=pq_public_key_file, kid=config.get_jwt_pq_public_key_kid(),
                     private_key_file=config.get_jwt_pq_private_key(),
                     pass_phrase=config.get_jwt_pq_private_key_pass_phrase(),
                     must_sign=algorithm != RS256)
        if pq.kid in keys:
            raise SigningKeyError("jwt-pq-public-key-kid must differ from jwt-public-key-kid")
        if algorithm != RS256:
            if pq.alg != algorithm:
                raise SigningKeyError(f"jwt-algorithm is {algorithm} but jwt-pq-public-key is an {pq.alg} key")
            active_kid = pq.kid
        keys[pq.kid] = pq

    # Retired keys go last: the active RSA key has to stay first in /certs
    for kid, public_key_file in parse_retired_keys(config.get_jwt_retired_public_keys()):
        retired = _retired_key(public_key_file=public_key_file, kid=kid)
        if retired.kid in keys:
            raise SigningKeyError(f"Retired key {public_key_file} has kid '{retired.kid}', which another key "
                                  f"already uses; every published key needs its own kid")
        keys[retired.kid] = retired

    return SigningKeySet(keys=keys, active_kid=active_kid)

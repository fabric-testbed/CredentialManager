"""Post-quantum (ML-DSA) token signing, and the key set that rolls it out.

The rollout has to be safe at every stage: nothing changes until a PQ key is
configured, a published key is not used for signing until the algorithm is
switched, and a misconfiguration stops the service at startup instead of
issuing tokens nobody can verify.
"""
import base64
import configparser
import hashlib
import os
import tempfile
from unittest import mock

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec as ec_keys, mldsa as crypto_mldsa, rsa
from fss_utils.jwt_manager import JWTManager, ValidateCode

from fabric_cm.credmgr.swagger_server.models.jwks import Jwks
from fabric_cm.credmgr.swagger_server.response.cors_response import _serialize
from fabric_cm.credmgr.token import mldsa, signing_keys
from fabric_cm.credmgr.token.signing_keys import (SigningKeyError, TEMPLATE_RSA_KID, load_signing_keys,
                                                  parse_retired_keys, rsa_thumbprint)


def _write_pair(directory, name, key, pass_phrase=None):
    encryption = serialization.BestAvailableEncryption(pass_phrase.encode()) if pass_phrase \
        else serialization.NoEncryption()
    private = os.path.join(directory, f"{name}-private.pem")
    public = os.path.join(directory, f"{name}-public.pem")
    with open(private, "wb") as fh:
        fh.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption))
    with open(public, "wb") as fh:
        fh.write(key.public_key().public_bytes(serialization.Encoding.PEM,
                                               serialization.PublicFormat.SubjectPublicKeyInfo))
    return private, public


@pytest.fixture(scope="module")
def keys():
    directory = tempfile.mkdtemp(prefix="credmgr-pq-")
    made = {
        "rsa": rsa.generate_private_key(public_exponent=65537, key_size=2048),
        "pq65": crypto_mldsa.MLDSA65PrivateKey.generate(),
        "pq65-other": crypto_mldsa.MLDSA65PrivateKey.generate(),
        "pq87": crypto_mldsa.MLDSA87PrivateKey.generate(),
        "rsa-other": rsa.generate_private_key(public_exponent=65537, key_size=2048),
    }
    files = {name: _write_pair(directory, name, key) for name, key in made.items()}
    files["pq65-encrypted"] = _write_pair(directory, "pq65-encrypted", made["pq65"], pass_phrase="s3cret")
    files["rsa-encrypted"] = _write_pair(directory, "rsa-encrypted", made["rsa"], pass_phrase="s3cret")
    not_a_key = os.path.join(directory, "not-a-key.pem")
    with open(not_a_key, "w") as fh:
        fh.write("not a key")
    ec = os.path.join(directory, "ec-public.pem")
    with open(ec, "wb") as fh:
        fh.write(ec_keys.generate_private_key(ec_keys.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    files["not-a-key"] = (not_a_key, not_a_key)
    files["ec"] = (ec, ec)
    files["missing"] = (os.path.join(directory, "absent.pem"),) * 2
    return files


class FakeConfig:
    """The [jwt] accessors load_signing_keys reads, and nothing else."""

    def __init__(self, keys, *, algorithm="RS256", pq=None, pq_private=None, pq_kid=None, pq_pass_phrase=None,
                 rsa="rsa", rsa_private=None, rsa_kid="rsa-kid", rsa_pass_phrase="", retired=None):
        self._rsa_private, self._rsa_public = keys[rsa_private or rsa][0], keys[rsa][1]
        self._rsa_kid = rsa_kid
        self._rsa_pass_phrase = rsa_pass_phrase
        # retired: (kid or None, key name) pairs, written the way the config file has them
        self._retired = ", ".join(f"{kid}={keys[name][1]}" if kid else keys[name][1]
                                  for kid, name in retired or []) or None
        self._algorithm = algorithm
        self._pq_public = keys[pq][1] if pq else None
        self._pq_private = keys[pq_private or pq][0] if pq else None
        self._pq_kid = pq_kid
        self._pq_pass_phrase = pq_pass_phrase

    def get_jwt_algorithm(self): return self._algorithm
    def get_jwt_public_key(self): return self._rsa_public
    def get_jwt_public_key_kid(self): return self._rsa_kid
    def get_jwt_private_key(self): return self._rsa_private
    def get_jwt_private_key_pass_phrase(self): return self._rsa_pass_phrase
    def get_jwt_retired_public_keys(self): return self._retired
    def get_jwt_pq_public_key(self): return self._pq_public
    def get_jwt_pq_public_key_kid(self): return self._pq_kid
    def get_jwt_pq_private_key(self): return self._pq_private
    def get_jwt_pq_private_key_pass_phrase(self): return self._pq_pass_phrase


def _issue(key, claims=None):
    code, token = JWTManager.encode_and_sign_with_private_key(
        validity=60, claims=dict(claims or {"sub": "user"}), private_key_file_name=key.private_key_file,
        pass_phrase=key.pass_phrase, kid=key.kid, algorithm=key.alg)
    assert code == ValidateCode.VALID, token
    return token


def _verify(key_set, token):
    """What OAuthCredMgr.validate_token does with the key set: kid picks the key, the key pins the algorithm."""
    key = key_set.get(jwt.get_unverified_header(token)["kid"])
    return jwt.decode(token, key=key.public_key, algorithms=[key.alg])


# --- rollout stages ---------------------------------------------------------

def test_default_is_rsa_only(keys):
    key_set = load_signing_keys(FakeConfig(keys))
    assert key_set.active.alg == "RS256"
    assert [k["kty"] for k in key_set.jwks()["keys"]] == ["RSA"]


def test_published_pq_key_does_not_sign_until_the_algorithm_is_switched(keys):
    key_set = load_signing_keys(FakeConfig(keys, pq="pq65"))
    assert key_set.active.alg == "RS256"
    assert [k["kty"] for k in key_set.jwks()["keys"]] == ["RSA", "AKP"]
    assert jwt.get_unverified_header(_issue(key_set.active))["alg"] == "RS256"


def test_switching_the_algorithm_signs_with_the_pq_key(keys):
    key_set = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65"))
    token = _issue(key_set.active)
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "ML-DSA-65"
    assert header["kid"] == key_set.active.kid
    assert _verify(key_set, token)["sub"] == "user"


def test_rsa_key_stays_first_in_certs_at_every_stage(keys):
    """Core API and the released Artifact Manager verify against the first listed key, and only RS256."""
    for config_args in (dict(pq="pq65"), dict(algorithm="ML-DSA-65", pq="pq65"),
                        dict(algorithm="ML-DSA-87", pq="pq87", pq_kid="0-sorts-before-rsa-kid")):
        first = load_signing_keys(FakeConfig(keys, **config_args)).jwks()["keys"][0]
        assert (first["kty"], first["alg"], first["kid"]) == ("RSA", "RS256", "rsa-kid")


def test_mldsa_support_is_detected_without_backend_internals(monkeypatch):
    from cryptography.exceptions import UnsupportedAlgorithm

    assert mldsa.is_supported() is True

    def unsupported(data):
        raise UnsupportedAlgorithm("ML-DSA-44 is not supported by this backend.")

    mldsa.is_supported.cache_clear()
    monkeypatch.setattr(mldsa._mldsa.MLDSA44PublicKey, "from_public_bytes", unsupported)
    try:
        assert mldsa.is_supported() is False
    finally:
        mldsa.is_supported.cache_clear()


def test_rs256_tokens_issued_before_the_switch_still_verify(keys):
    before = load_signing_keys(FakeConfig(keys, pq="pq65"))
    after = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65"))
    assert _verify(after, _issue(before.active))["sub"] == "user"


def test_encrypted_pq_private_key(keys):
    key_set = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65-encrypted",
                                           pq_pass_phrase="s3cret"))
    assert _verify(key_set, _issue(key_set.active))["sub"] == "user"


def test_pq_kid_defaults_to_the_jwk_thumbprint(keys):
    key_set = load_signing_keys(FakeConfig(keys, pq="pq65"))
    jwk = key_set.jwks()["keys"][1]
    assert jwk["kid"] == mldsa.thumbprint(jwk)
    assert load_signing_keys(FakeConfig(keys, pq="pq65", pq_kid="chosen")).jwks()["keys"][1]["kid"] == "chosen"


# --- misconfiguration stops startup ----------------------------------------

@pytest.mark.parametrize("config_args, message", [
    (dict(algorithm="ES256"), "Unsupported jwt-algorithm"),
    (dict(algorithm="none"), "Unsupported jwt-algorithm"),
    (dict(algorithm="ML-DSA-65"), "jwt-pq-public-key is not set"),
    (dict(algorithm="ML-DSA-65", pq="pq87"), "is an ML-DSA-87 key"),
    (dict(algorithm="ML-DSA-65", pq="pq65", pq_private="pq65-other"), "not a pair"),
    (dict(algorithm="ML-DSA-65", pq="pq65", pq_private="rsa"), "not a pair"),
    (dict(pq="rsa"), "not an ML-DSA public key"),
    (dict(pq="pq65", pq_kid="rsa-kid"), "must differ"),
    # RSA: the pair, the key type and the minimum size
    (dict(rsa_private="rsa-other"), "jwt-private-key and jwt-public-key are not a pair"),
    (dict(rsa_private="pq65"), "jwt-private-key and jwt-public-key are not a pair"),
    (dict(rsa_private="rsa-encrypted"), "Unable to load the RSA private key jwt-private-key"),
    (dict(rsa_private="rsa-encrypted", rsa_pass_phrase="wrong"), "Unable to load the RSA private key"),
    (dict(rsa_private="missing"), "Unable to load the RSA private key"),
    (dict(rsa="pq65"), "is not an RSA public key"),
    # Retired keys
    (dict(retired=[("rsa-kid", "rsa-other")]), "another key already uses"),
    (dict(pq="pq65", pq_kid="pq-kid", retired=[("pq-kid", "rsa-other")]), "another key already uses"),
    (dict(retired=[("old", "rsa-other"), ("old", "pq65")]), "another key already uses"),
    (dict(rsa_kid=None, retired=[(None, "rsa")]), "another key already uses"),
    (dict(retired=[("old", "missing")]), "Unable to load the retired public key"),
    (dict(retired=[("old", "not-a-key")]), "Unable to load the retired public key"),
    (dict(retired=[("old", "ec")]), "neither an RSA nor an ML-DSA public key"),
])
def test_bad_configuration_is_refused(keys, config_args, message):
    with pytest.raises(SigningKeyError, match=message):
        load_signing_keys(FakeConfig(keys, **config_args))


def test_retired_key_without_a_kid_collides_only_when_it_is_the_same_key(keys):
    """Two defaulted kids collide exactly when they are thumbprints of the same key."""
    with pytest.raises(SigningKeyError, match="another key already uses"):
        load_signing_keys(FakeConfig(keys, rsa_kid=None, retired=[(None, "rsa")]))
    load_signing_keys(FakeConfig(keys, rsa_kid=None, retired=[(None, "rsa-other")]))


@pytest.mark.parametrize("value", ["=/etc/credmgr/old.pem", "old=", " = "])
def test_malformed_retired_entry_is_refused(value):
    with pytest.raises(SigningKeyError, match="Malformed jwt-retired-public-keys"):
        parse_retired_keys(value)


def test_retired_entries_are_parsed():
    assert parse_retired_keys(None) == [] and parse_retired_keys("  ") == []
    assert parse_retired_keys("old=/a.pem, /b.pem ,,k2 = /c.pem") == [("old", "/a.pem"), (None, "/b.pem"),
                                                                      ("k2", "/c.pem")]


# --- the RSA key ------------------------------------------------------------

def test_encrypted_rsa_private_key_with_the_right_pass_phrase(keys):
    key_set = load_signing_keys(FakeConfig(keys, rsa_private="rsa-encrypted", rsa_pass_phrase="s3cret"))
    assert _verify(key_set, _issue(key_set.active))["sub"] == "user"


def test_rsa_pair_is_checked_even_when_the_pq_key_signs(keys):
    with pytest.raises(SigningKeyError, match="not a pair"):
        load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65", rsa_private="rsa-other"))


@pytest.mark.parametrize("configured", [None, ""])
def test_rsa_kid_defaults_to_the_rfc7638_thumbprint(keys, configured):
    key_set = load_signing_keys(FakeConfig(keys, rsa_kid=configured))
    jwk = key_set.jwks()["keys"][0]
    # Computed independently, from the published JWK, the way RFC 7638 section 3 states it
    canonical = '{"e":"%s","kty":"RSA","n":"%s"}' % (jwk["e"], jwk["n"])
    expected = base64.urlsafe_b64encode(hashlib.sha256(canonical.encode()).digest()).rstrip(b"=").decode()
    assert jwk["kid"] == expected == key_set.active.kid
    assert jwt.get_unverified_header(_issue(key_set.active))["kid"] == expected


def test_rfc7638_example_key_has_the_rfc_thumbprint():
    """The key and thumbprint of RFC 7638 section 3.1."""
    n = ("0vx7agoebGcQSuuPiLJXZptN9nndrQmbXEps2aiAFbWhM78LhWx4cbbfAAtVT86zwu1RK7aPFFxuhDR1L6tSoc_BJECPebWKRXjBZCiFV4n3ok"
         "njhMstn64tZ_2W-5JsGY4Hc5n9yBXArwl93lqt7_RN5w6Cf0h4QyQ5v-65YGjQR0_FDW2QvzqY368QQMicAtaSqzs8KJZgnYb9c7d0zgdAZHzu"
         "6qMQvRL5hajrn1n91CbOpbISD08qNLyrdkt-bFTWhAI4vMQFh6WeZu0fM4lFd2NcRwr3XPksINHaQ-G_xBniIqbw0Ls1jF44-csFCur-kEgU8a"
         "wapJzKnqDKgw")
    public_key = jwt.algorithms.RSAAlgorithm.from_jwk({"kty": "RSA", "n": n, "e": "AQAB"})
    assert rsa_thumbprint(public_key) == "NzbLsXh8uDCcd-6MNwXF4W_7noWXFZAfHkxZsRGC9Xs"


def test_configured_rsa_kid_is_used_unchanged(keys):
    key_set = load_signing_keys(FakeConfig(keys, rsa_kid="what-is-already-published"))
    assert key_set.jwks()["keys"][0]["kid"] == "what-is-already-published"
    assert jwt.get_unverified_header(_issue(key_set.active))["kid"] == "what-is-already-published"


def test_defaulted_rsa_and_pq_kids_differ(keys):
    key_set = load_signing_keys(FakeConfig(keys, rsa_kid=None, pq="pq65"))
    rsa_kid, pq_kid = (k["kid"] for k in key_set.jwks()["keys"])
    assert rsa_kid != pq_kid


def test_old_template_kid_still_starts_but_is_called_out(keys):
    """Refusing it would strand every token already issued under that kid."""
    logger = mock.Mock()
    key_set = load_signing_keys(FakeConfig(keys, rsa_kid=TEMPLATE_RSA_KID), logger=logger)
    assert key_set.active.kid == TEMPLATE_RSA_KID
    assert "config_template" in logger.warning.call_args[0][0]

    logger = mock.Mock()
    load_signing_keys(FakeConfig(keys), logger=logger)
    logger.warning.assert_not_called()


def test_config_template_ships_no_usable_kid():
    template = configparser.ConfigParser()
    template.read(os.path.join(os.path.dirname(__file__), os.pardir, "config_template"))
    assert template.get("jwt", "jwt-public-key-kid").strip() == ""
    with open(os.path.join(os.path.dirname(__file__), os.pardir, "config_template")) as fh:
        assert TEMPLATE_RSA_KID not in fh.read()


def test_2048_bit_rsa_key_is_accepted(keys):
    assert signing_keys.MIN_RSA_KEY_BITS == 2048
    assert load_signing_keys(FakeConfig(keys)).active.public_key.key_size == 2048


def test_rsa_key_under_the_minimum_is_refused(keys, monkeypatch):
    """Shown by raising the minimum over the 2048-bit test key, so that no
    breakable key is ever generated, even in a temporary directory."""
    monkeypatch.setattr(signing_keys, "MIN_RSA_KEY_BITS", 2049)
    with pytest.raises(SigningKeyError, match=r"rsa-public\.pem is a 2048-bit RSA key; .* at least 2049 bits"):
        load_signing_keys(FakeConfig(keys))


# --- rotation: retired keys -------------------------------------------------

def test_rotated_rsa_key_keeps_verifying_and_never_signs(keys):
    before = load_signing_keys(FakeConfig(keys, rsa="rsa-other", rsa_kid="old-kid"))
    old_token = _issue(before.active)

    after = load_signing_keys(FakeConfig(keys, rsa_kid="new-kid", retired=[("old-kid", "rsa-other")]))
    assert _verify(after, old_token)["sub"] == "user"

    new_token = _issue(after.active)
    assert jwt.get_unverified_header(new_token)["kid"] == "new-kid"
    assert _verify(after, new_token)["sub"] == "user"

    retired = after.get("old-kid")
    assert retired.private_key_file is None and retired.pass_phrase is None
    assert after.active.kid == "new-kid"

    # Without the retired entry the old token is exactly what the issue describes: unverifiable
    assert load_signing_keys(FakeConfig(keys, rsa_kid="new-kid")).get("old-kid") is None


def test_certs_order_is_signing_rsa_then_pq_then_retired(keys):
    key_set = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65", pq_kid="pq-kid",
                                           retired=[("0-old-rsa", "rsa-other"), ("0-old-pq", "pq87")]))
    published = key_set.jwks()["keys"]
    assert [k["kid"] for k in published] == ["rsa-kid", "pq-kid", "0-old-rsa", "0-old-pq"]
    assert [(k["kty"], k["alg"]) for k in published] == [("RSA", "RS256"), ("AKP", "ML-DSA-65"), ("RSA", "RS256"),
                                                         ("AKP", "ML-DSA-87")]
    # Public halves only
    for k in published:
        assert not {"d", "p", "q", "dp", "dq", "qi", "priv"} & set(k)


def test_retired_pq_key_verifies_its_tokens_with_its_own_algorithm(keys):
    before = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-87", pq="pq87", pq_kid="old-pq"))
    old_token = _issue(before.active)
    after = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65", retired=[("old-pq", "pq87")]))
    assert after.get("old-pq").alg == "ML-DSA-87"
    assert _verify(after, old_token)["sub"] == "user"
    assert after.active.alg == "ML-DSA-65"


def test_retired_kid_defaults_to_the_thumbprint(keys):
    key_set = load_signing_keys(FakeConfig(keys, retired=[(None, "rsa-other"), (None, "pq87")]))
    _, old_rsa, old_pq = key_set.jwks()["keys"]
    assert old_rsa["kid"] == rsa_thumbprint(key_set.get(old_rsa["kid"]).public_key)
    assert old_pq["kid"] == mldsa.thumbprint(old_pq)


def test_no_retired_keys_changes_nothing(keys):
    assert len(load_signing_keys(FakeConfig(keys)).jwks()["keys"]) == 1


def test_certs_response_with_retired_keys(keys):
    jwks = load_signing_keys(FakeConfig(keys, pq="pq65", retired=[("old-rsa", "rsa-other"),
                                                                 ("old-pq", "pq87")])).jwks()
    served = _serialize(Jwks.from_dict(jwks))["keys"]
    assert served == jwks["keys"]
    assert [k["kid"] for k in served][2:] == ["old-rsa", "old-pq"]
    assert "pub" not in served[2] and "n" not in served[3]


# --- signatures -------------------------------------------------------------

def test_tampered_pq_token_is_rejected(keys):
    key_set = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65"))
    header, payload, signature = _issue(key_set.active).split(".")
    forged_payload = jwt.utils.base64url_encode(b'{"sub":"admin"}').decode()
    with pytest.raises(jwt.InvalidSignatureError):
        _verify(key_set, ".".join([header, forged_payload, signature]))


def test_pq_token_from_another_key_is_rejected(keys):
    key_set = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65"))
    other = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65-other", pq_kid=key_set.active.kid))
    with pytest.raises(jwt.InvalidSignatureError):
        _verify(key_set, _issue(other.active))


def test_a_key_only_verifies_its_own_algorithm(keys):
    """A token naming the PQ kid but another algorithm must not be accepted, and nor the reverse."""
    key_set = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-65", pq="pq65"))
    rsa_key, pq_key = key_set.get("rsa-kid"), key_set.active

    with open(rsa_key.private_key_file, "rb") as fh:
        rsa_private = serialization.load_pem_private_key(fh.read(), password=None)
    rs256_with_pq_kid = jwt.encode({"sub": "user"}, rsa_private, algorithm="RS256", headers={"kid": pq_key.kid})
    with pytest.raises(jwt.InvalidAlgorithmError):
        _verify(key_set, rs256_with_pq_kid)

    with pytest.raises(jwt.InvalidAlgorithmError):
        jwt.decode(_issue(pq_key), key=rsa_key.public_key, algorithms=[rsa_key.alg])

    with pytest.raises(jwt.InvalidKeyError):
        jwt.decode(_issue(pq_key), key=rsa_key.public_key, algorithms=["ML-DSA-65"])


def test_parameter_sets_do_not_mix(keys):
    pq87 = load_signing_keys(FakeConfig(keys, algorithm="ML-DSA-87", pq="pq87")).active
    with pytest.raises(jwt.InvalidAlgorithmError):
        jwt.decode(_issue(pq87), key=pq87.public_key, algorithms=["ML-DSA-65"])
    with pytest.raises(jwt.InvalidKeyError):
        jwt.get_algorithm_by_name("ML-DSA-65").prepare_key(pq87.public_key)


# --- JWK --------------------------------------------------------------------

def test_jwk_round_trip_and_shape(keys):
    jwk = load_signing_keys(FakeConfig(keys, pq="pq65")).jwks()["keys"][1]
    assert set(jwk) == {"kty", "alg", "pub", "kid", "use"}
    assert (jwk["kty"], jwk["alg"], jwk["use"]) == ("AKP", "ML-DSA-65", "sig")
    assert mldsa.to_jwk(mldsa.from_jwk(jwk))["pub"] == jwk["pub"]


def test_jwk_with_private_material_or_wrong_type_is_refused(keys):
    jwk = load_signing_keys(FakeConfig(keys, pq="pq65")).jwks()["keys"][1]
    for bad in (dict(jwk, priv="AAAA"), dict(jwk, kty="RSA"), dict(jwk, alg="ML-DSA-99"), dict(jwk, pub="AAAA")):
        with pytest.raises(jwt.InvalidKeyError):
            mldsa.from_jwk(bad)


def test_certs_response_carries_each_key_types_own_members(keys):
    """/certs goes through the generated model; an AKP key must keep pub and not grow RSA members."""
    jwks = load_signing_keys(FakeConfig(keys, pq="pq65")).jwks()
    rsa_jwk, pq_jwk = _serialize(Jwks.from_dict(jwks))["keys"]
    assert rsa_jwk == jwks["keys"][0] and "pub" not in rsa_jwk
    assert pq_jwk == jwks["keys"][1] and "n" not in pq_jwk and "e" not in pq_jwk

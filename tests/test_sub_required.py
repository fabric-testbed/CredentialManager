#!/usr/bin/env python3
"""No Fabric token is issued without a subject, and no RSA key under 2048 bits is generated.

Services validating Fabric tokens are moving to reject a token without `sub`.
The identity claims are copied from the identity provider's ID token, which on
the cookie path is decoded without checking its own signature, so their shape
is taken on trust. A token missing `sub` must be refused here, not at every
verifier. (The 2048-bit minimum at startup is covered in test_pq_signing.py.)
"""
import hashlib
import importlib.util
import os
import time
from datetime import datetime, timezone
from unittest import mock

import pytest

from fabric_cm.db.db_api import DbApi

# Importing the core package creates the schema, which needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.core import oauth_credmgr
    from fabric_cm.credmgr.core.oauth_credmgr import OAuthCredMgr, OAuthCredMgrError, TokenState
    from fabric_cm.credmgr.swagger_server import signing_keys
from fabric_cm.credmgr.common.exceptions import TokenError
from fabric_cm.credmgr.swagger_server.response.cors_response import cors_error
from fabric_cm.credmgr.token import token_encoder
from fabric_cm.credmgr.token.token_encoder import TokenEncoder
from fss_utils.jwt_manager import ValidateCode

from token_fakes import FakeDb

EMAIL = "u@example.org"
PROJECT = "11111111-2222-3333-4444-555555555555"
PARENT = "parent.header.signature"
PARENT_HASH = OAuthCredMgr._OAuthCredMgr__generate_token_hash(token=PARENT)

# Every way a claim set can fail to carry a usable subject
NO_SUB = [{}, {"sub": None}, {"sub": ""}, {"sub": "   "}, {"sub": 12345}, {"sub": ["u"]}]
NO_SUB_IDS = ["absent", "null", "empty", "blank", "number", "list"]


# --- TokenEncoder ----------------------------------------------------------

def encode(idp_claims: dict) -> str:
    """The real encoder and signer; only the lookup of projects and roles is faked."""
    ldap = mock.Mock()
    ldap.get_user_and_project_info.return_value = (EMAIL, [], [])
    with mock.patch.object(token_encoder.CmLdapMgrSingleton, "get", return_value=ldap), \
            mock.patch.object(token_encoder.CONFIG_OBJ, "get_token_life_time", return_value=4 * 3600):
        encoder = TokenEncoder(id_token="ci-logon", idp_claims=idp_claims, project_id=PROJECT, scope="all")
        key = signing_keys.active
        return encoder.encode(private_key=key.private_key_file, validity_in_seconds=4 * 3600, kid=key.kid,
                              pass_phrase=key.pass_phrase, algorithm=key.alg)


@pytest.mark.parametrize("claims", NO_SUB, ids=NO_SUB_IDS)
def test_encoder_refuses_claims_without_a_subject(claims):
    signer = mock.Mock()
    with mock.patch.object(token_encoder.JWTManager, "encode_and_sign_with_private_key", signer), \
            pytest.raises(TokenError, match="no subject"):
        encode(dict(claims, email=EMAIL, aud="test"))
    signer.assert_not_called()


def test_encoder_signs_claims_with_a_subject():
    import jwt
    token = encode({"sub": "http://cilogon.org/serverA/users/1", "email": EMAIL, "aud": "test"})
    key = signing_keys.active
    claims = jwt.decode(token, key=key.public_key, algorithms=[key.alg], audience="test")
    assert claims["sub"] == "http://cilogon.org/serverA/users/1"
    assert claims["exp"] > time.time()


# --- issuing a user token --------------------------------------------------

@pytest.fixture
def db():
    db = FakeDb()
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        yield db


@pytest.fixture
def events():
    with mock.patch.object(oauth_credmgr, "log_event") as log_event:
        yield log_event


def issue(idp_claims: dict) -> dict:
    """Through the real create path and the real encoder, as from a vouch cookie's ID token."""
    validator = mock.Mock()
    validator.validate_jwt.return_value = (ValidateCode.VALID, idp_claims)
    ldap = mock.Mock()
    ldap.get_user_and_project_info.return_value = (EMAIL, [], [])
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: setattr(self, "log", mock.Mock())), \
            mock.patch.object(oauth_credmgr, "jwt_validator", validator), \
            mock.patch.object(token_encoder.CmLdapMgrSingleton, "get", return_value=ldap), \
            mock.patch.object(oauth_credmgr.CONFIG_OBJ, "get_token_life_time", return_value=4 * 3600), \
            mock.patch.object(oauth_credmgr.Utils, "is_facility_operator", return_value=False):
        return OAuthCredMgr().create_token(project_id=PROJECT, project_name=None, scope="all",
                                           ci_logon_id_token="ci-logon", refresh_token="REFRESH",
                                           remote_addr="1.2.3.4", user_email=EMAIL, lifetime=4)


@pytest.mark.parametrize("claims", NO_SUB, ids=NO_SUB_IDS)
def test_no_user_token_without_a_subject(db, events, claims):
    with pytest.raises(OAuthCredMgrError) as exc:
        issue(dict(claims, email=EMAIL, aud="test"))
    assert exc.value.get_http_error_code() == 400
    assert "no subject (sub)" in str(exc.value)
    assert db.rows == []
    events.assert_not_called()
    # Told to the caller, not turned into "an internal error occurred"
    assert "no subject (sub)" in bytes(cors_error(exc.value).body).decode()


def test_user_token_with_a_subject_is_issued_as_before(db, events):
    result = issue({"sub": "http://cilogon.org/serverA/users/1", "email": EMAIL, "aud": "test"})
    assert result["refresh_token"] == "REFRESH"
    (row,) = db.rows
    assert row["token_sha256"] == hashlib.sha256(result["id_token"].encode()).hexdigest()
    assert row["state"] == TokenState.Valid.value
    assert events.call_count == 1


# --- minting an agent token ------------------------------------------------

def parent_claims(**extra) -> dict:
    now = int(time.time())
    claims = {"iss": "https://cm.example.invalid", "aud": "test", "sub": "http://cilogon.org/serverA/users/1",
              "email": EMAIL, "uuid": "user-uuid", "projects": [{"uuid": PROJECT, "name": "P", "tags": []}],
              "roles": [], "scope": "resource", "iat": now, "exp": now + 4 * 3600}
    claims.update(extra)
    return claims


def mint(claims: dict) -> dict:
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: None):
        return OAuthCredMgr().create_agent_token(parent_token=PARENT, parent_claims=claims, slices=["new"],
                                                 remote_addr="10.0.0.1")


@pytest.fixture
def parent(db):
    db.add_token(user_id="user-uuid", user_email=EMAIL, project_id=PROJECT, token_hash=PARENT_HASH,
                 token_sha256=hashlib.sha256(PARENT.encode()).hexdigest(), state=TokenState.Valid.value,
                 created_at=datetime.now(timezone.utc),
                 expires_at=datetime.fromtimestamp(parent_claims()["exp"], tz=timezone.utc),
                 created_from="x", comment="parent token")


@pytest.mark.parametrize("claims", NO_SUB, ids=NO_SUB_IDS)
def test_no_agent_token_from_a_parent_without_a_subject(db, events, parent, claims):
    parent_without_sub = parent_claims()
    del parent_without_sub["sub"]
    parent_without_sub.update(claims)
    with pytest.raises(OAuthCredMgrError) as exc:
        mint(parent_without_sub)
    assert exc.value.get_http_error_code() == 400
    assert "no subject (sub)" in str(exc.value)
    assert [r["token_hash"] for r in db.rows] == [PARENT_HASH]
    events.assert_not_called()


def test_agent_token_from_a_parent_with_a_subject_is_minted(db, events, parent):
    mint(parent_claims())
    assert len(db.rows) == 2


# --- generating keys -------------------------------------------------------

def load_script():
    path = os.path.join(os.path.dirname(__file__), os.pardir, "scripts", "generate_jwt_keys.py")
    spec = importlib.util.spec_from_file_location("generate_jwt_keys", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("bits", ["1024", "2047", "0"])
def test_script_refuses_to_generate_a_short_rsa_key(tmp_path, capsys, bits):
    out = tmp_path / "jwt"
    with pytest.raises(SystemExit) as exc:
        load_script().main(["--out", str(out), "--rsa-bits", bits])
    assert exc.value.code == 2
    assert "--rsa-bits must be at least 2048" in capsys.readouterr().err
    assert not out.exists()


def test_script_prints_the_kid_credential_manager_would_derive(tmp_path, capsys):
    from fabric_cm.credmgr.token.signing_keys import load_signing_keys
    out = tmp_path / "jwt"
    assert load_script().main(["--out", str(out), "--rsa-bits", "2048"]) == 0
    printed = dict(line.split(" = ", 1) for line in capsys.readouterr().out.splitlines()
                   if line.startswith("jwt-") and " = " in line)

    class Config:
        def get_jwt_algorithm(self): return "RS256"
        def get_jwt_public_key(self): return str(out / "public.pem")
        def get_jwt_public_key_kid(self): return None
        def get_jwt_private_key(self): return str(out / "private.pem")
        def get_jwt_private_key_pass_phrase(self): return None
        def get_jwt_pq_public_key(self): return str(out / "pq-public.pem")
        def get_jwt_pq_public_key_kid(self): return None
        def get_jwt_pq_private_key(self): return str(out / "pq-private.pem")
        def get_jwt_pq_private_key_pass_phrase(self): return None
        def get_jwt_retired_public_keys(self): return None

    rsa_jwk, pq_jwk = load_signing_keys(Config()).jwks()["keys"]
    assert printed["jwt-public-key-kid"] == rsa_jwk["kid"]
    assert printed["jwt-pq-public-key-kid"] == pq_jwk["kid"]

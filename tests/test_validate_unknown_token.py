#!/usr/bin/env python3
"""POST /tokens/validate on a well-signed token CM has no record of.

validate_token raised OAuthCredMgrError(404) inside a try whose
`except Exception` turned it into a bare Exception, which the response layer
answers with a 500. It failed closed; the answer was wrong. Unknown is now a 4xx
reported as invalid, and revoked and expired are reported as before.
"""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from fabric_cm.db.db_api import DbApi

# Importing the core package creates the schema, which needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.core import oauth_credmgr
    from fabric_cm.credmgr.core.oauth_credmgr import OAuthCredMgr, OAuthCredMgrError, TokenState
    from fabric_cm.credmgr.swagger_server.response import tokens_controller
from fabric_cm.credmgr.swagger_server.models.token_post import TokenPost

from token_fakes import FakeDb, row

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = "test-kid"


def sign(expires_in: timedelta) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": "u", "aud": oauth_credmgr.CONFIG_OBJ.get_oauth_client_id(),
                       "iat": now - timedelta(hours=1), "exp": now + expires_in},
                      KEY, algorithm="RS256", headers={"kid": KID})


@pytest.fixture(autouse=True)
def environment():
    keys = mock.Mock()
    keys.get.side_effect = lambda kid: SimpleNamespace(public_key=KEY.public_key(), alg="RS256") \
        if kid == KID else None
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: None), \
            mock.patch.object(oauth_credmgr, "log_event"), \
            mock.patch.object(oauth_credmgr, "signing_keys", keys), \
            mock.patch.object(oauth_credmgr.CONFIG_OBJ, "get_vouch_secret", return_value="secret"):
        yield


def stored(token: str, state: TokenState) -> dict:
    return row(OAuthCredMgr._OAuthCredMgr__generate_token_hash(token=token), state)


def validate(db, token):
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        return OAuthCredMgr().validate_token(token=token)


def validate_route(db, token):
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        return tokens_controller.tokens_validate_post(TokenPost(type="identity", token=token))


def test_unknown_token_is_invalid_not_an_internal_error():
    token = sign(timedelta(hours=1))
    with pytest.raises(OAuthCredMgrError) as raised:
        validate(FakeDb(), token)
    assert 400 <= raised.value.get_http_error_code() < 500
    assert "INVALID" in str(raised.value)

    response = validate_route(FakeDb(), token)
    assert response.status_code == 404
    assert "INVALID" in json.loads(response.body)["errors"][0]["details"]


def test_revoked_token_is_revoked():
    token = sign(timedelta(hours=1))
    state, claims = validate(FakeDb([stored(token, TokenState.Revoked)]), token)
    assert state == "Revoked" and claims["sub"] == "u"


def test_valid_token_is_valid():
    token = sign(timedelta(hours=1))
    assert validate(FakeDb([stored(token, TokenState.Valid)]), token)[0] == "Valid"


def test_expired_token_is_expired():
    token = sign(-timedelta(minutes=5))
    # Whether or not CM still has the row
    assert validate(FakeDb(), token)[0] == "Expired"
    assert validate(FakeDb([stored(token, TokenState.Revoked)]), token)[0] == "Expired"


def test_badly_signed_token_is_still_rejected():
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    claims = jwt.decode(sign(timedelta(hours=1)), options={"verify_signature": False})
    forged = jwt.encode(claims, other, algorithm="RS256", headers={"kid": KID})
    with pytest.raises(Exception, match="INVALID"):
        validate(FakeDb([stored(forged, TokenState.Valid)]), forged)

#!/usr/bin/env python3
"""A token too long for an Authorization header is refused when it is requested.

Tokens travel in `Authorization: Bearer ...`, and every proxy bounds the size
of a header line (this repo's nginx: 32k). An all-project token for a user in
a couple of hundred projects, or an agent token naming many slices, can exceed
that. It used to be issued and recorded, and then refused by a proxy with no
useful error. Now the request is answered with 400 and nothing is recorded.
"""
import hashlib
import time
from datetime import datetime, timezone
from unittest import mock

import jwt
import pytest

from fabric_cm.db.db_api import DbApi

# Importing the core package creates the schema, which needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.core import oauth_credmgr
    from fabric_cm.credmgr.core.oauth_credmgr import OAuthCredMgr, OAuthCredMgrError, TokenState
    from fabric_cm.credmgr.swagger_server import signing_keys
from fabric_cm.credmgr.swagger_server.response.cors_response import cors_error
from fss_utils.jwt_manager import JWTManager, ValidateCode

from token_fakes import FakeDb

EMAIL = "u@example.org"
PROJECT = "11111111-2222-3333-4444-555555555555"
PARENT = "parent.header.signature"
PARENT_HASH = OAuthCredMgr._OAuthCredMgr__generate_token_hash(token=PARENT)


def projects(count: int) -> list:
    return [{"name": f"Project number {i} with a typical name", "uuid": f"{i:08d}-2222-3333-4444-555555555555",
             "project_type": "research"} for i in range(count)]


class FakeEncoder:
    """Stands in for TokenEncoder, which needs the Core API. Signs a real token
    with the real signing key, carrying as many projects as the test asks for."""
    project_count = 1

    def __init__(self, *, project_id, **kwargs):
        self.project_id = project_id
        self.claims = {"uuid": "u", "email": EMAIL, "sub": "u", "projects": projects(self.project_count)}

    def encode(self, *, private_key, kid, algorithm, validity_in_seconds, pass_phrase=None):
        code, token = JWTManager.encode_and_sign_with_private_key(
            validity=validity_in_seconds, claims=dict(self.claims), private_key_file_name=private_key,
            pass_phrase=pass_phrase, kid=kid, algorithm=algorithm)
        assert code == ValidateCode.VALID, token
        return token


class FakeSession:
    """Stands in for the identity provider's token endpoint."""

    def __init__(self, *args, **kwargs):
        pass

    def refresh_token(self, *args, **kwargs):
        return {"refresh_token": "NEW-REFRESH", "id_token": "cilogon-id-token"}


@pytest.fixture
def db():
    db = FakeDb()
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        yield db


@pytest.fixture
def events():
    with mock.patch.object(oauth_credmgr, "log_event") as log_event:
        yield log_event


@pytest.fixture
def credmgr(db, events):
    validator = mock.Mock()
    validator.validate_jwt.return_value = (ValidateCode.VALID, {"sub": "u"})
    FakeEncoder.project_count = 1
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: setattr(self, "log", mock.Mock())), \
            mock.patch.object(oauth_credmgr, "jwt_validator", validator), \
            mock.patch.object(oauth_credmgr, "TokenEncoder", FakeEncoder), \
            mock.patch.object(oauth_credmgr, "OAuth2Session", FakeSession), \
            mock.patch.object(oauth_credmgr.CONFIG_OBJ, "get_token_life_time", return_value=4 * 3600), \
            mock.patch.object(oauth_credmgr.Utils, "is_facility_operator", return_value=False):
        yield OAuthCredMgr()


def limit(size):
    return mock.patch.object(oauth_credmgr.CONFIG_OBJ, "get_max_token_size", return_value=size)


def create(credmgr, project_id=PROJECT):
    return credmgr.create_token(project_id=project_id, project_name=None, scope="all",
                                ci_logon_id_token="ci-logon", refresh_token="REFRESH", remote_addr="1.2.3.4",
                                user_email=EMAIL, lifetime=4)


# --- user tokens -----------------------------------------------------------

def test_default_limit_fits_a_32k_header_with_the_bearer_prefix():
    assert oauth_credmgr.CONFIG_OBJ.get_max_token_size() == 30000
    assert len("Authorization: Bearer ") + 30000 < 32 * 1024


def test_all_project_token_over_the_default_limit_is_refused_and_not_recorded(credmgr, db, events):
    FakeEncoder.project_count = 250
    with pytest.raises(OAuthCredMgrError) as exc:
        create(credmgr, project_id="all")
    assert exc.value.get_http_error_code() == 400
    assert "specific project" in str(exc.value)
    assert db.rows == []
    events.assert_not_called()

    response = cors_error(exc.value)
    assert response.status_code == 400
    assert "specific project" in bytes(response.body).decode()


def test_all_project_token_under_the_limit_is_issued_as_before(credmgr, db, events):
    FakeEncoder.project_count = 50
    result = create(credmgr, project_id="all")
    key = signing_keys.active
    claims = jwt.decode(result["id_token"], key=key.public_key, algorithms=[key.alg])
    assert len(claims["projects"]) == 50
    assert result["refresh_token"] == "REFRESH"
    (row,) = db.rows
    assert row["token_sha256"] == hashlib.sha256(result["id_token"].encode()).hexdigest()
    assert events.call_count == 1


def test_limit_is_on_the_signed_token_and_is_inclusive(credmgr, db):
    """Signature included: a token exactly at the limit is issued, one character over is not."""
    size = len(create(credmgr)["id_token"])
    assert len(db.rows) == 1

    with limit(size):
        assert len(create(credmgr)["id_token"]) == size
    assert len(db.rows) == 2

    with limit(size - 1), pytest.raises(OAuthCredMgrError) as exc:
        create(credmgr)
    assert exc.value.get_http_error_code() == 400
    assert f"{size} characters" in str(exc.value) and str(size - 1) in str(exc.value)
    assert len(db.rows) == 2


def test_refused_refresh_still_returns_the_new_refresh_token(credmgr, db, events):
    """The caller's refresh token is spent by then; the 400 must carry its replacement."""
    FakeEncoder.project_count = 250
    with pytest.raises(OAuthCredMgrError) as exc:
        credmgr.refresh_token(refresh_token="OLD-REFRESH", project_id="all", project_name=None, scope="all",
                              remote_addr="1.2.3.4")
    assert exc.value.get_http_error_code() == 400
    assert exc.value.refresh_token == "NEW-REFRESH"
    assert "specific project" in str(exc.value)
    assert db.rows == []
    events.assert_not_called()

    response = cors_error(exc.value)
    assert response.status_code == 400
    assert response.headers.get("X-Refresh-Token") == "NEW-REFRESH"


def test_refresh_under_the_limit_is_unchanged(credmgr, db):
    result = credmgr.refresh_token(refresh_token="OLD-REFRESH", project_id=PROJECT, project_name=None,
                                   scope="all", remote_addr="1.2.3.4")
    assert result["refresh_token"] == "NEW-REFRESH"
    assert [r["state"] for r in db.rows] == [TokenState.Refreshed.value]


# --- agent tokens ----------------------------------------------------------

def parent_claims(project_count=1) -> dict:
    now = int(time.time())
    return {"iss": "https://cm.example.invalid", "aud": "test", "sub": "http://cilogon.org/serverA/users/1",
            "email": EMAIL, "uuid": "user-uuid", "projects": projects(project_count), "roles": [],
            "scope": "resource", "iat": now, "exp": now + 4 * 3600}


@pytest.fixture
def parent(db):
    db.add_token(user_id="user-uuid", user_email=EMAIL, project_id=PROJECT, token_hash=PARENT_HASH,
                 token_sha256=hashlib.sha256(PARENT.encode()).hexdigest(), state=TokenState.Valid.value,
                 created_at=datetime.now(timezone.utc),
                 expires_at=datetime.fromtimestamp(parent_claims()["exp"], tz=timezone.utc),
                 created_from="x", comment="parent token")


def mint(credmgr, claims, slices):
    return credmgr.create_agent_token(parent_token=PARENT, parent_claims=claims, slices=slices,
                                      remote_addr="10.0.0.1")


def slices(count: int) -> list:
    return [f"{i:08d}-bbbb-cccc-dddd-eeeeeeeeeeee" for i in range(count)]


def test_agent_token_over_the_limit_is_refused_and_not_recorded(credmgr, db, events, parent):
    """The most slices allowed, on top of an all-project parent that was itself under the limit."""
    with pytest.raises(OAuthCredMgrError) as exc:
        mint(credmgr, parent_claims(project_count=150), slices(oauth_credmgr.MAX_AGENT_SCOPE_SLICES))
    assert exc.value.get_http_error_code() == 400
    assert "fewer slices" in str(exc.value)
    assert [r["token_hash"] for r in db.rows] == [PARENT_HASH]
    events.assert_not_called()


def test_the_same_parent_with_fewer_slices_is_issued(credmgr, db, events, parent):
    result = mint(credmgr, parent_claims(project_count=150), ["new"])
    assert len(result["id_token"]) <= 30000
    assert len(db.rows) == 2
    assert events.call_count == 1


def test_agent_token_limit_is_inclusive(credmgr, db, parent):
    # jti is a fresh uuid each time but always the same length
    size = len(mint(credmgr, parent_claims(), ["new"])["id_token"])
    with limit(size):
        assert len(mint(credmgr, parent_claims(), ["new"])["id_token"]) == size
    with limit(size - 1), pytest.raises(OAuthCredMgrError) as exc:
        mint(credmgr, parent_claims(), ["new"])
    assert exc.value.get_http_error_code() == 400
    assert len(db.rows) == 3


# --- the setting -----------------------------------------------------------

@pytest.mark.parametrize("configured, expected", [(None, 30000), ("", 30000), ("  ", 30000), ("12000", 12000)])
def test_setting_is_optional(configured, expected):
    parser = oauth_credmgr.CONFIG_OBJ.config_parser
    had = parser.has_option("runtime", "max-token-size")
    previous = parser.get("runtime", "max-token-size") if had else None
    try:
        if configured is None:
            parser.remove_option("runtime", "max-token-size")
        else:
            parser.set("runtime", "max-token-size", configured)
        assert oauth_credmgr.CONFIG_OBJ.get_max_token_size() == expected
    finally:
        if had:
            parser.set("runtime", "max-token-size", previous)
        else:
            parser.remove_option("runtime", "max-token-size")

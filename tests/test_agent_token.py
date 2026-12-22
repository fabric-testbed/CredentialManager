#!/usr/bin/env python3
"""Agent tokens: minted from a user's token for an AI agent acting for that user.

The minimal step of secure-agents spec 05 A4. The agent token keeps the
parent's identity and project, so services that accept FABRIC tokens today
accept it, and adds actor, jti, parent and agent_scope.slices. It never outlives
its parent, cannot mint another agent token, and is revoked with its parent.
"""
import hashlib
import time
import uuid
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

from token_fakes import FakeDb

EMAIL = "u@example.org"
PROJECT = "11111111-2222-3333-4444-555555555555"
SLICE = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
PARENT = "parent.header.signature"


def parent_claims(*, exp_in: int = 4 * 3600, **extra) -> dict:
    now = int(time.time())
    claims = {
        "iss": "https://cm.example.invalid",
        "aud": "test",
        "sub": "http://cilogon.org/serverA/users/1",
        "email": EMAIL,
        "uuid": "user-uuid",
        "projects": [{"uuid": PROJECT, "name": "P", "tags": []}],
        "roles": [],
        "scope": "resource",
        "iat": now,
        "exp": now + exp_in,
        "id_token": PARENT,
    }
    claims.update(extra)
    return claims


@pytest.fixture
def credmgr():
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: None), \
            mock.patch.object(oauth_credmgr, "log_event"):
        yield OAuthCredMgr()


PARENT_HASH = OAuthCredMgr._OAuthCredMgr__generate_token_hash(token=PARENT)


@pytest.fixture
def db():
    # The parent as CM recorded it when it issued it
    db = FakeDb()
    now = datetime.now(timezone.utc)
    db.add_token(user_id="user-uuid", user_email=EMAIL, project_id=PROJECT, token_hash=PARENT_HASH,
                 token_sha256=hashlib.sha256(PARENT.encode()).hexdigest(), state=TokenState.Valid.value,
                 created_at=now, expires_at=datetime.fromtimestamp(parent_claims()["exp"], tz=timezone.utc),
                 created_from="x", comment="parent token")
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        yield db


def mint(credmgr, claims=None, **kwargs):
    kwargs.setdefault("slices", ["new"])
    return credmgr.create_agent_token(parent_token=PARENT, parent_claims=claims or parent_claims(),
                                      remote_addr="10.0.0.1", **kwargs)


def decode(token: str) -> dict:
    key = signing_keys.active
    return jwt.decode(token, key=key.public_key, algorithms=[key.alg], audience="test")


def test_agent_token_carries_identity_and_agent_claims(credmgr, db):
    result = mint(credmgr, slices=["new", SLICE])
    claims = decode(result["id_token"])

    assert claims["actor"] == "agent"
    assert uuid.UUID(claims["jti"])
    assert claims["parent"] == hashlib.sha256(PARENT.encode()).hexdigest()
    assert claims["agent_scope"] == {"slices": ["new", SLICE]}
    # Unchanged, so the Orchestrator and other services accept it today
    for k in ("sub", "email", "uuid", "projects", "roles", "scope", "iss", "aud"):
        assert claims[k] == parent_claims()[k]
    assert "id_token" not in claims
    assert "refresh_token" not in result


def test_agent_token_is_recorded_with_its_parent(credmgr, db):
    result = mint(credmgr)
    (row,) = [r for r in db.rows if r.get("actor") == "agent"]
    assert row["actor"] == "agent"
    assert row["project_id"] == PROJECT
    assert row["token_hash"] == result["token_hash"]
    assert row["token_sha256"] == hashlib.sha256(result["id_token"].encode()).hexdigest()
    assert row["parent_token_hash"] is not None
    assert row["state"] == TokenState.Valid.value


def test_agent_token_never_outlives_its_parent(credmgr, db):
    claims = parent_claims(exp_in=3600)
    result = mint(credmgr, claims, lifetime=24)
    assert decode(result["id_token"])["exp"] <= claims["exp"]


def test_requested_lifetime_applies_when_shorter_than_parent(credmgr, db):
    before = int(time.time())
    result = mint(credmgr, parent_claims(exp_in=48 * 3600), lifetime=2)
    exp = decode(result["id_token"])["exp"]
    assert before + 2 * 3600 - 5 <= exp <= before + 2 * 3600 + 5


def test_agent_token_cannot_mint_another(credmgr, db):
    with pytest.raises(OAuthCredMgrError) as e:
        mint(credmgr, parent_claims(actor="agent"))
    assert e.value.get_http_error_code() == 403
    assert len(db.rows) == 1


@pytest.mark.parametrize("slices", [[], ["not-a-uuid"], ["../etc"]])
def test_bad_slice_scope_is_rejected(credmgr, db, slices):
    with pytest.raises(OAuthCredMgrError):
        mint(credmgr, slices=slices)
    assert len(db.rows) == 1


def test_slice_scope_is_normalised_and_deduplicated(credmgr, db):
    result = mint(credmgr, slices=[SLICE.upper(), SLICE, " new "])
    assert decode(result["id_token"])["agent_scope"]["slices"] == [SLICE, "new"]


@pytest.mark.parametrize("lifetime", [0, 337])
def test_lifetime_out_of_range_is_rejected(credmgr, db, lifetime):
    with pytest.raises(OAuthCredMgrError):
        mint(credmgr, lifetime=lifetime)


def test_parent_about_to_expire_is_rejected(credmgr, db):
    with pytest.raises(OAuthCredMgrError):
        mint(credmgr, parent_claims(exp_in=30))


def test_parent_without_project_is_rejected(credmgr, db):
    with pytest.raises(OAuthCredMgrError):
        mint(credmgr, parent_claims(projects=[]))


def test_revoking_the_parent_revokes_its_agent_tokens(credmgr, db):
    parent_hash = PARENT_HASH
    a = mint(credmgr)
    b = mint(credmgr, slices=[SLICE])

    with mock.patch.object(oauth_credmgr.Utils, "is_facility_operator", return_value=False):
        credmgr.revoke_identity_token(token_hash=parent_hash, cookie=None, user_email=EMAIL, project_id=PROJECT)
        revoked = credmgr.get_token_revoke_list(project_id=PROJECT)

    states = {r["token_hash"]: r["state"] for r in db.rows}
    assert states[parent_hash] == TokenState.Revoked.value
    assert states[a["token_hash"]] == TokenState.Revoked.value
    assert states[b["token_hash"]] == TokenState.Revoked.value
    # Services enforcing revocation see the agent tokens on the list too
    for t in (a, b):
        assert hashlib.sha256(t["id_token"].encode()).hexdigest() in revoked


def test_revoking_an_agent_token_leaves_the_parent(credmgr, db):
    parent_hash = PARENT_HASH
    a = mint(credmgr)

    with mock.patch.object(oauth_credmgr.Utils, "is_facility_operator", return_value=False):
        credmgr.revoke_identity_token(token_hash=a["token_hash"], cookie=None, user_email=EMAIL,
                                      project_id=PROJECT)

    states = {r["token_hash"]: r["state"] for r in db.rows}
    assert states[a["token_hash"]] == TokenState.Revoked.value
    assert states[parent_hash] == TokenState.Valid.value


def test_startup_adds_the_agent_columns_to_an_existing_table():
    from test_revoke_list_sha256 import run_create_db
    statements = run_create_db()
    assert 'ALTER TABLE "Tokens" ADD COLUMN IF NOT EXISTS actor VARCHAR' in statements
    assert 'ALTER TABLE "Tokens" ADD COLUMN IF NOT EXISTS parent_token_hash VARCHAR' in statements
    assert ('CREATE INDEX IF NOT EXISTS "ix_Tokens_parent_token_hash" ON "Tokens" (parent_token_hash)'
            in statements)


def _client(claims=None):
    from fastapi.testclient import TestClient
    with mock.patch.object(DbApi, "create_db"):
        from fabric_cm.credmgr.swagger_server.app import create_app
        from fabric_cm.credmgr.swagger_server import dependencies
    app = create_app()
    if claims is not None:
        app.dependency_overrides[dependencies.get_token_claims] = lambda: claims
    return TestClient(app)


def test_route_requires_a_bearer_token():
    response = _client().post("/credmgr/tokens/create_agent", json={"slices": ["new"]})
    assert response.status_code == 401


def test_route_mints_from_the_bearer_token(db):
    with mock.patch.object(oauth_credmgr, "log_event"):
        response = _client(parent_claims()).post("/credmgr/tokens/create_agent",
                                                 json={"slices": [SLICE], "lifetime": 1})
    assert response.status_code == 200, response.text
    (token,) = response.json()["data"]
    assert decode(token["id_token"])["agent_scope"] == {"slices": [SLICE]}
    assert [r["actor"] for r in db.rows if r.get("actor")] == ["agent"]


@pytest.mark.parametrize("parent_state", ["revoked", "deleted"])
def test_parent_revoked_during_minting_leaves_no_valid_agent_token(credmgr, db, parent_state):
    """A revoke whose cascade ran after authentication but before the insert."""
    if parent_state == "revoked":
        db.update_token(token_hash=PARENT_HASH, state=TokenState.Revoked.value)
    else:
        db.remove_token(token_hash=PARENT_HASH)
    with pytest.raises(OAuthCredMgrError) as e:
        mint(credmgr)
    assert e.value.get_http_error_code() == 401
    (child,) = [r for r in db.rows if r.get("actor") == "agent"]
    assert child["state"] == TokenState.Revoked.value


def _states(db):
    return {r["token_hash"]: r["state"] for r in db.rows}


def test_deleting_the_parent_revokes_and_keeps_its_agent_tokens(credmgr, db):
    a = mint(credmgr)
    credmgr.delete_tokens(token_hash=PARENT_HASH)

    states = _states(db)
    assert PARENT_HASH not in states
    assert states[a["token_hash"]] == TokenState.Revoked.value
    revoked = credmgr.get_token_revoke_list(project_id=PROJECT)
    assert hashlib.sha256(a["id_token"].encode()).hexdigest() in revoked


def test_deleting_all_tokens_keeps_live_agent_tokens_revoked(credmgr, db):
    a = mint(credmgr)
    deleted, kept = credmgr.delete_tokens(user_email=EMAIL)

    assert (deleted, kept) == (1, 1)
    assert _states(db) == {a["token_hash"]: TokenState.Revoked.value}


def test_deleting_a_live_agent_token_revokes_it(credmgr, db):
    a = mint(credmgr)
    with pytest.raises(OAuthCredMgrError) as e:
        credmgr.delete_tokens(token_hash=a["token_hash"])
    assert e.value.get_http_error_code() == 409
    states = _states(db)
    assert states[a["token_hash"]] == TokenState.Revoked.value
    assert states[PARENT_HASH] == TokenState.Valid.value


def test_agent_token_minted_during_parent_deletion_is_revoked(credmgr, db):
    """A mint that inserts its row while DELETE is between reading the tokens
    and removing the parent: the cascade runs after the removal and finds it."""
    late = {}
    remove = db.remove_token

    def remove_then_race(*, token_hash):
        if token_hash == PARENT_HASH and not late:
            late.update(mint(credmgr))      # parent still present: the mint succeeds
        remove(token_hash=token_hash)

    with mock.patch.object(db, "remove_token", side_effect=remove_then_race):
        credmgr.delete_tokens(token_hash=PARENT_HASH)

    assert _states(db)[late["token_hash"]] == TokenState.Revoked.value


def _fail_first_agent_revoke(db):
    """update_token that fails once, on the first agent token it is asked to revoke."""
    update = db.update_token
    failed = []

    def flaky(*, token_hash, state):
        if token_hash != PARENT_HASH and not failed:
            failed.append(token_hash)
            raise RuntimeError("database went away")
        update(token_hash=token_hash, state=state)
    return mock.patch.object(db, "update_token", side_effect=flaky)


def test_retrying_a_failed_parent_delete_revokes_its_agent_tokens(credmgr, db):
    a = mint(credmgr)
    with _fail_first_agent_revoke(db), pytest.raises(RuntimeError):
        credmgr.delete_tokens(token_hash=PARENT_HASH, user_email=EMAIL)
    # The parent's row is gone and the agent token is still valid
    assert PARENT_HASH not in _states(db)
    assert _states(db)[a["token_hash"]] == TokenState.Valid.value

    credmgr.delete_tokens(token_hash=PARENT_HASH, user_email=EMAIL)
    assert _states(db)[a["token_hash"]] == TokenState.Revoked.value


def test_retry_cannot_revoke_another_users_agent_tokens(credmgr, db):
    a = mint(credmgr)
    db.remove_token(token_hash=PARENT_HASH)
    credmgr.delete_tokens(token_hash=PARENT_HASH, user_email="other@example.org")
    assert _states(db)[a["token_hash"]] == TokenState.Valid.value


def test_retrying_a_failed_delete_all_revokes_agent_tokens(credmgr, db):
    a = mint(credmgr)
    with _fail_first_agent_revoke(db), pytest.raises(RuntimeError):
        credmgr.delete_tokens(user_email=EMAIL)
    credmgr.delete_tokens(user_email=EMAIL)
    assert _states(db)[a["token_hash"]] == TokenState.Revoked.value


def test_retry_is_scoped_by_user_id(credmgr, db):
    a = mint(credmgr)
    db.remove_token(token_hash=PARENT_HASH)
    credmgr.delete_tokens(token_hash=PARENT_HASH, user_id="someone-else")
    assert _states(db)[a["token_hash"]] == TokenState.Valid.value

    credmgr.delete_tokens(token_hash=PARENT_HASH, user_id="user-uuid")
    assert _states(db)[a["token_hash"]] == TokenState.Revoked.value


def test_retry_without_an_owner_revokes_nothing(credmgr, db):
    a = mint(credmgr)
    db.remove_token(token_hash=PARENT_HASH)
    credmgr.delete_tokens(token_hash=PARENT_HASH)
    assert _states(db)[a["token_hash"]] == TokenState.Valid.value


def test_token_list_marks_agent_tokens_with_their_parent(db):
    """GET /tokens shows actor and parent_token_hash, so the GUI can label agent tokens."""
    with mock.patch.object(oauth_credmgr, "log_event"):
        from fabric_cm.credmgr.swagger_server import dependencies
        client = _client(parent_claims())
        client.app.dependency_overrides[dependencies.get_login_or_token_claims] = lambda: parent_claims()
        assert client.post("/credmgr/tokens/create_agent", json={"slices": ["new"]}).status_code == 200
        response = client.get(f"/credmgr/tokens?project_id={PROJECT}&limit=200&offset=0")
    assert response.status_code == 200, response.text
    rows = {t["comment"]: t for t in response.json()["data"]}
    parent = rows.pop("parent token")
    (agent,) = rows.values()
    assert "actor" not in parent and "parent_token_hash" not in parent
    assert agent["actor"] == "agent"
    assert agent["parent_token_hash"] == PARENT_HASH == parent["token_hash"]

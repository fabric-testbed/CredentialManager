#!/usr/bin/env python3
"""Deleting a token must not take it off the revoke list.

The revoke list is built from rows in the Tokens table, so a revoked token
stays on it only while its row exists. DELETE /tokens and
DELETE /tokens/{token_hash} keep a revoked token until it expires; everything
else can still be deleted.
"""
import json
from datetime import timedelta
from unittest import mock

import pytest

from fabric_cm.db.db_api import DbApi

# Importing the core package creates the schema, which needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.core import oauth_credmgr
    from fabric_cm.credmgr.core.oauth_credmgr import OAuthCredMgr, OAuthCredMgrError, TokenState
    from fabric_cm.credmgr.swagger_server.response import tokens_controller

from token_fakes import FakeDb, row

EXPIRED = -timedelta(days=1)
EMAIL = "u@example.org"


@pytest.fixture
def credmgr():
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: None), \
            mock.patch.object(oauth_credmgr, "log_event"):
        yield OAuthCredMgr()


def mixed_rows():
    return (
        [row(f"revoked-{n}", TokenState.Revoked, token_sha256=f"{n:064x}") for n in range(4)]
        + [row(f"revoked-expired-{n}", TokenState.Revoked, expires_in=EXPIRED) for n in range(2)]
        + [row(f"valid-{n}", TokenState.Valid) for n in range(3)]
        + [row(f"refreshed-{n}", TokenState.Refreshed) for n in range(2)]
        + [row(f"valid-expired-{n}", TokenState.Valid, expires_in=EXPIRED) for n in range(2)]
    )


def test_delete_all_keeps_revoked_unexpired_and_deletes_the_rest(credmgr):
    rows = mixed_rows()
    db = FakeDb(rows)
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        deleted, kept = credmgr.delete_tokens(user_email=EMAIL)
        revoke_list = credmgr.get_token_revoke_list(project_id="A")

    assert [c["limit"] for c in db.calls][0] is None
    assert (deleted, kept) == (9, 4)
    assert sorted(r["token_hash"] for r in db.rows) == [f"revoked-{n}" for n in range(4)]
    assert sorted(db.removed) == sorted(r["token_hash"] for r in rows if not r["token_hash"].startswith("revoked-")
                                        or "expired" in r["token_hash"])
    # Still on the revoke list after the delete
    assert sorted(revoke_list) == sorted(f"{n:064x}" for n in range(4))


def test_delete_all_handles_more_than_a_page(credmgr):
    rows = [row(f"revoked-{n}", TokenState.Revoked) for n in range(7)] + \
           [row(f"valid-{n}", TokenState.Valid) for n in range(8)]
    db = FakeDb(rows)
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        assert credmgr.delete_tokens(user_email=EMAIL) == (8, 7)
    assert len(db.rows) == 7


def test_delete_one_revoked_unexpired_is_refused_and_kept(credmgr):
    db = FakeDb([row("revoked-0", TokenState.Revoked)])
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        with pytest.raises(OAuthCredMgrError) as raised:
            credmgr.delete_tokens(token_hash="revoked-0", user_email=EMAIL)
    assert raised.value.get_http_error_code() == 409
    assert db.removed == [] and len(db.rows) == 1


@pytest.mark.parametrize("name,state,expires_in", [
    ("revoked-expired", TokenState.Revoked, EXPIRED),
    ("valid", TokenState.Valid, timedelta(days=7)),
    ("valid-expired", TokenState.Valid, EXPIRED),
])
def test_delete_one_that_is_not_revoked_and_unexpired(credmgr, name, state, expires_in):
    db = FakeDb([row(name, state, expires_in=expires_in)])
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        assert credmgr.delete_tokens(token_hash=name, user_email=EMAIL) == (1, 0)
    assert db.removed == [name] and db.rows == []


def call_delete_route(db, token_hash):
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: None), \
            mock.patch.object(oauth_credmgr, "log_event"), \
            mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        return tokens_controller.tokens_delete_token_hash_delete(token_hash=token_hash,
                                                                 claims={OAuthCredMgr.EMAIL: EMAIL})


def test_delete_route_answers_409_for_revoked_unexpired():
    token_hash = "a" * 64
    db = FakeDb([row(token_hash, TokenState.Revoked)])
    response = call_delete_route(db, token_hash)
    assert response.status_code == 409
    assert "revoked" in json.loads(response.body)["errors"][0]["details"]
    assert len(db.rows) == 1


def test_delete_all_route_reports_deleted_and_kept():
    db = FakeDb([row("r", TokenState.Revoked), row("v", TokenState.Valid)])
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: None), \
            mock.patch.object(oauth_credmgr, "log_event"), \
            mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        response = tokens_controller.tokens_delete_delete(claims={OAuthCredMgr.EMAIL: EMAIL})
    assert response.status_code == 200
    details = json.loads(response.body)["data"][0]["details"]
    assert "Deleted 1 token(s)" in details and "kept 1 revoked token(s)" in details

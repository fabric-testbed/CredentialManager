#!/usr/bin/env python3
"""Revoking an identity token by the hash clients compute.

CM keys tokens by `token_hash`, a PBKDF2 of the token. fabrictestbed's
TokenManager.revoke_token, and fabric-cli when given --tokenhash, send plain
sha256(token) instead. CM falls back to `token_sha256`, with the same scoping,
so those clients can revoke, and the row it revokes is the one on the revoke list.
"""
import hashlib
from unittest import mock

import pytest

from fabric_cm.db.db_api import DbApi

# Importing the core package creates the schema, which needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.core import oauth_credmgr
    from fabric_cm.credmgr.core.oauth_credmgr import OAuthCredMgr, OAuthCredMgrError, TokenState

from token_fakes import FakeDb, row

EMAIL = "u@example.org"
TOKEN = "header.payload.signature"
SHA = hashlib.sha256(TOKEN.encode()).hexdigest()


@pytest.fixture
def credmgr():
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: None), \
            mock.patch.object(oauth_credmgr, "log_event"):
        yield OAuthCredMgr()


def revoke(credmgr, db, token_hash, *, operator=False, user_email=EMAIL, project_id="A"):
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db), \
            mock.patch.object(oauth_credmgr.Utils, "is_facility_operator", return_value=operator):
        credmgr.revoke_identity_token(token_hash=token_hash, cookie=None, user_email=user_email,
                                      project_id=project_id)
        return credmgr.get_token_revoke_list(project_id="A")


def state_of(db, name):
    return next(r["state"] for r in db.rows if r["token_hash"] == name)


def test_revoke_by_pbkdf2_token_hash_still_works(credmgr):
    db = FakeDb([row("pbkdf2-1", TokenState.Valid, token_sha256=SHA)])
    assert revoke(credmgr, db, "pbkdf2-1") == [SHA]
    assert state_of(db, "pbkdf2-1") == TokenState.Revoked.value


def test_revoke_by_sha256_revokes_the_row_and_lists_it(credmgr):
    db = FakeDb([row("pbkdf2-1", TokenState.Valid, token_sha256=SHA),
                 row("pbkdf2-2", TokenState.Valid, token_sha256="f" * 64)])
    assert revoke(credmgr, db, SHA) == [SHA]
    assert state_of(db, "pbkdf2-1") == TokenState.Revoked.value
    assert state_of(db, "pbkdf2-2") == TokenState.Valid.value


def test_revoke_by_sha256_is_scoped_to_the_caller(credmgr):
    db = FakeDb([row("pbkdf2-1", TokenState.Valid, token_sha256=SHA, user_email="other@example.org")])
    with pytest.raises(OAuthCredMgrError):
        revoke(credmgr, db, SHA)
    assert state_of(db, "pbkdf2-1") == TokenState.Valid.value


def test_facility_operator_revokes_any_token_by_sha256(credmgr):
    db = FakeDb([row("pbkdf2-1", TokenState.Valid, token_sha256=SHA, user_email="other@example.org")])
    assert revoke(credmgr, db, SHA, operator=True) == [SHA]


def test_unknown_hash_is_not_found(credmgr):
    db = FakeDb([row("pbkdf2-1", TokenState.Valid, token_sha256=SHA)])
    with pytest.raises(OAuthCredMgrError):
        revoke(credmgr, db, "0" * 64)
    assert state_of(db, "pbkdf2-1") == TokenState.Valid.value


def test_token_from_before_token_sha256_is_not_found_by_sha256(credmgr):
    db = FakeDb([row("pbkdf2-old", TokenState.Valid)])
    with pytest.raises(OAuthCredMgrError):
        revoke(credmgr, db, SHA)

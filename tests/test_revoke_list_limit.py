#!/usr/bin/env python3
"""The revoke list, and the deletes that clean up tokens, cover every matching row (#131).

`OAuthCredMgr.get_tokens` and `DbApi.get_tokens` default to `limit=5` for the
paged `GET /tokens` endpoint. Callers that need every row and do not pass
`limit=None` get at most five rows. `/tokens/revoke_list` was one of them, so
services that check it went on accepting a revoked token until it expired.
"""

from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest

from fabric_cm.db.db_api import DbApi

# Importing the core package creates the schema, which needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.core import oauth_credmgr
    from fabric_cm.credmgr.core.oauth_credmgr import OAuthCredMgr, TokenState


class FakeDb:
    """Stands in for DB_OBJ, applying the same filters, ordering and default limit the real query does."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = []
        self.removed = []

    def get_tokens(
        self,
        *,
        user_id=None,
        user_email=None,
        project_id=None,
        token_hash=None,
        expires=None,
        states=None,
        offset=0,
        limit=5,
        token_sha256=None,
        parent_token_hash=None,
    ):
        self.calls.append({"expires": expires, "states": states, "limit": limit})
        wanted = {
            "user_id": user_id,
            "user_email": user_email,
            "project_id": project_id,
            "token_hash": token_hash,
            "token_sha256": token_sha256,
            "parent_token_hash": parent_token_hash,
        }
        rows = [
            dict(r)
            for r in self.rows
            if all(v is None or r.get(k) == v for k, v in wanted.items())
            and (expires is None or r["expires_at"] < expires)
            and (states is None or r["state"] in states)
        ]
        rows.sort(key=lambda r: r["expires_at"], reverse=True)
        if offset is not None and limit is not None:
            rows = rows[offset : offset + limit]
        return rows

    def remove_token(self, *, token_hash):
        self.removed.append(token_hash)


def token(
    n: int,
    state: TokenState,
    project_id: str = "A",
    expires_in: timedelta = timedelta(days=7),
) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "token_hash": f"{project_id}-{state.name}-{n}",
        "token_sha256": f"sha256-{project_id}-{state.name}-{n}",
        "state": state.value,
        "project_id": project_id,
        "user_id": "u",
        "user_email": "u@example.org",
        "created_at": now - timedelta(days=1),
        "expires_at": now + expires_in + timedelta(minutes=n),
    }


def revoked(project_id: str, count: int) -> list:
    return [token(n, TokenState.Revoked, project_id) for n in range(count)]


@pytest.fixture
def credmgr():
    with (
        mock.patch.object(OAuthCredMgr, "__init__", lambda self: None),
        mock.patch.object(oauth_credmgr, "log_event"),
    ):
        yield OAuthCredMgr()


def revoke_list(credmgr, rows, project_id):
    with mock.patch.object(oauth_credmgr, "DB_OBJ", FakeDb(rows)):
        return credmgr.get_token_revoke_list(project_id=project_id)


def test_revoke_list_for_a_project_is_complete(credmgr):
    rows = revoked("A", 7) + revoked("B", 3)
    assert sorted(revoke_list(credmgr, rows, "A")) == sorted(
        r["token_sha256"] for r in revoked("A", 7)
    )


def test_revoke_list_without_project_is_complete(credmgr):
    rows = revoked("A", 7) + revoked("B", 3)
    assert sorted(revoke_list(credmgr, rows, None)) == sorted(
        r["token_sha256"] for r in rows
    )


def test_revoke_list_excludes_other_states(credmgr):
    others = [
        token(n, state)
        for n, state in enumerate(
            [
                TokenState.Nascent,
                TokenState.Valid,
                TokenState.Refreshed,
                TokenState.Expired,
            ]
            * 2
        )
    ]
    rows = revoked("A", 7) + others
    assert sorted(revoke_list(credmgr, rows, None)) == sorted(
        r["token_sha256"] for r in revoked("A", 7)
    )


def test_delete_expired_tokens_requests_every_row(credmgr):
    rows = [token(n, TokenState.Valid, expires_in=-timedelta(days=1)) for n in range(7)]
    db = FakeDb(rows)
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        credmgr.delete_expired_tokens(user_email="u@example.org")
    assert [c["limit"] for c in db.calls] == [None]
    assert sorted(db.removed) == sorted(r["token_hash"] for r in rows)


def test_delete_all_tokens_for_a_user_removes_every_row(credmgr):
    rows = [token(n, TokenState.Valid) for n in range(7)]
    db = FakeDb(rows)
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        credmgr.delete_tokens(user_email="u@example.org")
    # Every query, including the lookups for agent tokens, asks for all rows
    assert db.calls and all(c["limit"] is None for c in db.calls)
    assert sorted(db.removed) == sorted(r["token_hash"] for r in rows)

"""A fake DB_OBJ for the Tokens table, shared by the revocation tests.

Applies the same filters, ordering and default limit as `DbApi`, and stores
what `add_token`, `update_token` and `remove_token` are given, so a test can
drive a token from creation through revocation to deletion without Postgres.
"""

from datetime import datetime, timedelta, timezone


class FakeDb:
    def __init__(self, rows=None):
        self.rows = [dict(r) for r in (rows or [])]
        self.calls = []
        self.removed = []

    def add_token(self, **kwargs):
        self.rows.append(dict(kwargs))

    def update_token(self, *, token_hash, state):
        for r in self.rows:
            if r["token_hash"] == token_hash:
                r["state"] = state

    def remove_token(self, *, token_hash):
        self.removed.append(token_hash)
        self.rows = [r for r in self.rows if r["token_hash"] != token_hash]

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
            # DbApi drops NULL columns from the dicts it returns
            {k: v for k, v in r.items() if v is not None}
            for r in self.rows
            if all(v is None or r.get(k) == v for k, v in wanted.items())
            and (expires is None or r["expires_at"] < expires)
            and (states is None or r["state"] in states)
        ]
        rows.sort(key=lambda r: r["expires_at"], reverse=True)
        if offset is not None and limit is not None:
            rows = rows[offset : offset + limit]
        return rows


def row(
    name: str,
    state,
    *,
    expires_in: timedelta = timedelta(days=7),
    project_id: str = "A",
    token_sha256: str = None,
    user_email: str = "u@example.org",
) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "token_hash": name,
        "token_sha256": token_sha256,
        "state": state.value,
        "project_id": project_id,
        "user_id": "u",
        "user_email": user_email,
        "created_at": now - timedelta(days=1),
        "expires_at": now + expires_in,
    }

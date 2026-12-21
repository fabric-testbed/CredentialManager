#!/usr/bin/env python3
"""The revoke list holds what the services that enforce revocation compute.

CM keys each token by `token_hash`, a PBKDF2 of the token salted with a server
secret. A service checking a bearer token against the revoke list computes
plain `sha256(token)`, so CM also stores `token_sha256`, the sha256 hex of the
compact JWS handed out as `id_token`, and the revoke list publishes that.
"""

import hashlib
import re
from types import SimpleNamespace
from unittest import mock

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from fabric_cm.db.db_api import DbApi

# Importing the core package creates the schema, which needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.core import oauth_credmgr
    from fabric_cm.credmgr.core.oauth_credmgr import OAuthCredMgr, TokenState
from fabric_cm.db import Base, Tokens
from fss_utils.jwt_manager import ValidateCode

from token_fakes import FakeDb, row


# --- Reference: fabric-core-api server/swagger_server/response_code/decorators.py
# Copied as is, with the cached list passed in instead of fetched. Artifact
# Manager, Publication Tracker, the Orchestrator and Ceph compute the same
# hashlib.sha256(token.encode()).hexdigest().
_CANONICAL_JWS = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def core_api_is_token_revoked(token: str, revocation_list) -> bool:
    if not _CANONICAL_JWS.fullmatch(token):
        return True
    try:
        token_hash = hashlib.new("sha256")
        token_hash.update(token.encode())
        if token_hash.hexdigest() in revocation_list:
            return True
    except Exception as exc:
        print(exc)
        return True
    return False


# --- end reference


PROJECT = "project-1"
EMAIL = "u@example.org"


class FakeEncoder:
    """Stands in for TokenEncoder, which needs the Core API, but signs a real compact JWS."""

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def __init__(self, *, project_id, **kwargs):
        self.project_id = project_id
        self.claims = {"uuid": "u", "email": EMAIL}

    def encode(self, *, kid, algorithm, **kwargs):
        pem = self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        return jwt.encode(
            {"sub": "u", "projects": [{"uuid": self.project_id}]},
            pem,
            algorithm=algorithm,
            headers={"kid": kid},
        )


@pytest.fixture
def credmgr():
    validator = mock.Mock()
    validator.validate_jwt.return_value = (ValidateCode.VALID, {"sub": "u"})
    keys = SimpleNamespace(
        active=SimpleNamespace(
            private_key_file="unused", kid="test-kid", pass_phrase=None, alg="RS256"
        )
    )
    with (
        mock.patch.object(OAuthCredMgr, "__init__", lambda self: setattr(self, "log", mock.Mock())),
        mock.patch.object(oauth_credmgr, "log_event"),
        mock.patch.object(oauth_credmgr, "jwt_validator", validator),
        mock.patch.object(oauth_credmgr, "signing_keys", keys),
        mock.patch.object(oauth_credmgr, "TokenEncoder", FakeEncoder),
        mock.patch.object(
            oauth_credmgr.CONFIG_OBJ, "get_vouch_secret", return_value="secret"
        ),
        mock.patch.object(
            oauth_credmgr.Utils, "is_facility_operator", return_value=False
        ),
    ):
        yield OAuthCredMgr()


def issue(credmgr, *, refresh=False) -> dict:
    """Create a token through the real create and save path."""
    return credmgr._OAuthCredMgr__generate_token_and_save_info(
        ci_logon_id_token="ci-logon",
        scope="all",
        remote_addr="1.2.3.4",
        project_id=PROJECT,
        lifetime=4,
        refresh=refresh,
    )


@pytest.mark.parametrize("refresh", [False, True], ids=["create", "refresh"])
def test_revoked_token_is_in_the_list_as_consumers_hash_it(credmgr, refresh):
    db = FakeDb()
    with mock.patch.object(oauth_credmgr, "DB_OBJ", db):
        issued = issue(credmgr, refresh=refresh)
        id_token = issued[OAuthCredMgr.ID_TOKEN]
        expected = hashlib.sha256(id_token.encode()).hexdigest()

        # Not revoked yet: the consumers let it through
        assert credmgr.get_token_revoke_list(project_id=PROJECT) == []
        assert not core_api_is_token_revoked(
            id_token, credmgr.get_token_revoke_list(project_id=PROJECT)
        )

        credmgr.revoke_identity_token(
            token_hash=issued[OAuthCredMgr.TOKEN_HASH],
            cookie=None,
            user_email=EMAIL,
            project_id=PROJECT,
        )

        # Revoked: the bearer token, hashed the way Core API hashes it, is on the list
        revoke_list = credmgr.get_token_revoke_list(project_id=PROJECT)
        assert core_api_is_token_revoked(id_token, revoke_list)
        assert revoke_list == [expected]

        [stored] = db.rows
        assert stored["token_sha256"] == expected
        # CM's own key is unchanged, and is still what callers get back
        assert stored["token_hash"] == issued[OAuthCredMgr.TOKEN_HASH] != expected


def test_legacy_rows_without_sha256_are_left_out(credmgr):
    rows = [
        row("legacy", TokenState.Revoked, project_id=PROJECT),
        row("new", TokenState.Revoked, project_id=PROJECT, token_sha256="ab" * 32),
    ]
    with mock.patch.object(oauth_credmgr, "DB_OBJ", FakeDb(rows)):
        assert credmgr.get_token_revoke_list(project_id=PROJECT) == ["ab" * 32]


def test_revoke_list_never_publishes_cm_token_hash(credmgr):
    rows = [
        row(
            f"pbkdf2-{n}",
            TokenState.Revoked,
            project_id=PROJECT,
            token_sha256=f"{n:064x}",
        )
        for n in range(7)
    ]
    with mock.patch.object(oauth_credmgr, "DB_OBJ", FakeDb(rows)):
        published = credmgr.get_token_revoke_list(project_id=PROJECT)
    assert sorted(published) == sorted(r["token_sha256"] for r in rows)


# --- Schema migration


def run_create_db():
    db = object.__new__(DbApi)
    db.db_engine = mock.MagicMock()
    conn = db.db_engine.begin.return_value.__enter__.return_value
    with mock.patch.object(Base.metadata, "create_all") as create_all:
        db.create_db()
    create_all.assert_called_once_with(conn)
    return [str(c.args[0]) for c in conn.execute.call_args_list]


def test_startup_adds_the_column_to_an_existing_table():
    statements = run_create_db()
    assert "pg_advisory_xact_lock" in statements[0]
    assert (
        'ALTER TABLE "Tokens" ADD COLUMN IF NOT EXISTS token_sha256 VARCHAR'
        in statements
    )
    index = [s for s in statements if s.startswith("CREATE INDEX")]
    assert (
        'CREATE INDEX IF NOT EXISTS "ix_Tokens_token_sha256" ON "Tokens" (token_sha256)'
        in index
    )


def test_startup_migration_is_idempotent():
    first, second = run_create_db(), run_create_db()
    assert first == second
    assert all("IF NOT EXISTS" in s for s in first[1:])


def test_migrated_and_fresh_tables_match():
    column = Tokens.__table__.c.token_sha256
    assert column.nullable
    [index] = [i for i in Tokens.__table__.indexes if [c.name for c in i.columns] == ["token_sha256"]]
    statements = run_create_db()
    # create_all on a fresh database makes an index of this name; the
    # migration must not add a second one under another name.
    assert any(f'"{index.name}"' in s for s in statements)

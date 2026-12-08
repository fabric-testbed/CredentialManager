#!/usr/bin/env python3
"""A failed refresh must say why, and must not cost the caller their login.

Refreshing exchanges the caller's refresh token at the identity provider
before the FABRIC token is built. If the second step fails - most often
because the requested project has expired - the old refresh token is already
spent. The answer used to be 500 with no replacement: an unactionable error
that also logged the caller out.
"""
import json
from unittest import mock

import pytest
from oauthlib.oauth2.rfc6749.errors import CustomOAuth2Error

from fabric_cm.db.db_api import DbApi

with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.core import oauth_credmgr
    from fabric_cm.credmgr.core.oauth_credmgr import OAuthCredMgr, OAuthCredMgrError

from fabric_cm.credmgr.external_apis.core_api import CoreApiError, ProjectAccessError
from fabric_cm.credmgr.swagger_server.response.cors_response import cors_error

GENERATE = "_OAuthCredMgr__generate_token_and_save_info"


def body(response):
    return json.loads(bytes(response.body).decode())


def returned_token(response):
    """The replacement refresh token: in a header, never in the body."""
    assert "refresh_token" not in body(response)
    assert "NEW-REFRESH" not in bytes(response.body).decode()
    return response.headers.get("X-Refresh-Token")


class FakeSession:
    """Stands in for the identity provider's token endpoint."""
    reply = None
    error = None

    def __init__(self, *args, **kwargs):
        pass

    def refresh_token(self, *args, **kwargs):
        if FakeSession.error:
            raise FakeSession.error
        return dict(FakeSession.reply)


@pytest.fixture
def credmgr():
    FakeSession.reply = {"refresh_token": "NEW-REFRESH", "id_token": "cilogon-id-token"}
    FakeSession.error = None
    with mock.patch.object(OAuthCredMgr, "__init__", lambda self: None), \
            mock.patch.object(oauth_credmgr, "OAuth2Session", FakeSession):
        mgr = OAuthCredMgr()
        mgr.log = mock.Mock()
        yield mgr


def refresh(mgr, generate):
    with mock.patch.object(OAuthCredMgr, GENERATE, generate):
        return mgr.refresh_token(refresh_token="OLD-REFRESH", project_id="p1", project_name=None,
                                 scope="all", remote_addr="10.0.0.1")


def test_success_returns_the_new_refresh_token(credmgr):
    result = refresh(credmgr, lambda self, **kw: {"id_token": "fabric-token"})
    assert result == {"id_token": "fabric-token", "refresh_token": "NEW-REFRESH"}


@pytest.mark.parametrize("message", ["Project CESNET-cloud-test is not active!",
                                     "User is not a member of Project: p1"])
def test_a_refused_project_is_forbidden_and_says_why(credmgr, message):
    def generate(self, **kw):
        raise ProjectAccessError(message)

    with pytest.raises(OAuthCredMgrError) as exc:
        refresh(credmgr, generate)
    assert exc.value.get_http_error_code() == 403
    assert str(exc.value) == message

    response = cors_error(exc.value)
    assert response.status_code == 403
    assert body(response)["errors"][0]["details"] == message


def test_a_refused_project_does_not_cost_the_caller_their_refresh_token(credmgr):
    def generate(self, **kw):
        raise ProjectAccessError("Project CESNET-cloud-test is not active!")

    with pytest.raises(OAuthCredMgrError) as exc:
        refresh(credmgr, generate)
    assert exc.value.refresh_token == "NEW-REFRESH"
    assert returned_token(cors_error(exc.value)) == "NEW-REFRESH"


def test_any_failure_after_the_exchange_returns_the_new_refresh_token(credmgr):
    def generate(self, **kw):
        raise CoreApiError("Core API error occurred status_code: 503")

    with pytest.raises(OAuthCredMgrError) as exc:
        refresh(credmgr, generate)
    assert exc.value.get_http_error_code() == 500
    response = cors_error(exc.value)
    assert response.status_code == 500
    assert returned_token(response) == "NEW-REFRESH"


def test_a_refresh_token_the_provider_refuses_is_unauthorized(credmgr):
    # CILogon answers "server_error" for a token it does not know.
    FakeSession.error = CustomOAuth2Error(error="server_error", description="server_error")
    generate = mock.Mock()

    with pytest.raises(OAuthCredMgrError) as exc:
        refresh(credmgr, generate)
    assert exc.value.get_http_error_code() == 401
    assert "log in again" in str(exc.value)
    assert "server_error" in str(exc.value)
    assert exc.value.refresh_token is None
    generate.assert_not_called()

    response = cors_error(exc.value)
    assert response.status_code == 401
    assert returned_token(response) is None


def test_the_refresh_token_is_never_echoed_or_logged(credmgr):
    FakeSession.error = CustomOAuth2Error(error="invalid_grant", description="bad token OLD-REFRESH")
    with pytest.raises(OAuthCredMgrError) as exc:
        refresh(credmgr, mock.Mock())
    assert "OLD-REFRESH" not in str(exc.value)
    assert "OLD-REFRESH" not in str(credmgr.log.mock_calls)


def test_errors_without_a_replacement_token_have_no_token_field():
    assert returned_token(cors_error(OAuthCredMgrError("nope", 400))) is None


def test_a_refused_project_is_forbidden_on_every_endpoint():
    # e.g. creating a token from the portal: not a bad gateway.
    response = cors_error(ProjectAccessError("Project X is not active!"))
    assert response.status_code == 403
    assert body(response)["errors"][0]["details"] == "Project X is not active!"
    assert cors_error(CoreApiError("503 from uis")).status_code == 502


def test_a_reply_without_an_id_token_still_returns_the_rotated_refresh_token(credmgr):
    FakeSession.reply = {"refresh_token": "NEW-REFRESH"}
    generate = mock.Mock()
    with pytest.raises(OAuthCredMgrError) as exc:
        refresh(credmgr, generate)
    generate.assert_not_called()
    assert returned_token(cors_error(exc.value)) == "NEW-REFRESH"


def test_a_reply_without_a_refresh_token_has_nothing_to_return(credmgr):
    FakeSession.reply = {"id_token": "cilogon-id-token"}
    with pytest.raises(OAuthCredMgrError) as exc:
        refresh(credmgr, mock.Mock())
    assert returned_token(cors_error(exc.value)) is None

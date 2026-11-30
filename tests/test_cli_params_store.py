"""The CLI create flow parks its parameters on the server across the login
redirect and hands the browser only a random handle. These pin the properties
that make that safe: the handle carries nothing from the request, it lasts
until the token is issued or it expires, and the store cannot be grown without bound from an
endpoint that is reachable before login.
"""
from unittest import mock

from fabric_cm.db.db_api import DbApi

# Importing the controller pulls in the core package, which creates the schema
# and so needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.swagger_server.response import tokens_controller
    from fabric_cm.credmgr.swagger_server.response.tokens_controller import _PendingCliParams


PARAMS = {"redirect_uri": "http://localhost:12345/callback", "project_id": "all",
          "project_name": None, "scope": "all", "lifetime": 4,
          "comment": "evil\r\nSet-Cookie: x=y"}


def test_the_handle_contains_nothing_from_the_request():
    store = _PendingCliParams()
    handle = store.put(PARAMS)
    assert handle.replace("-", "").replace("_", "").isalnum()
    for value in PARAMS.values():
        if isinstance(value, str):
            assert value not in handle
    assert store.put(PARAMS) != handle


def test_a_handle_survives_a_failed_attempt_so_a_reload_can_retry():
    # Creating the token can fail after the params were restored (an upstream
    # is down). The retry is a reload with the same cookie, so reading the
    # params must not use them up.
    store = _PendingCliParams()
    handle = store.put(PARAMS)
    assert store.get(handle) == PARAMS
    assert store.get(handle) == PARAMS


def test_a_handle_is_gone_once_the_token_is_issued():
    store = _PendingCliParams()
    handle = store.put(PARAMS)
    store.discard(handle)
    assert store.get(handle) is None
    store.discard(handle)
    store.discard(None)


def test_unknown_and_empty_handles_return_nothing():
    store = _PendingCliParams()
    assert store.get("not-a-handle") is None
    assert store.get("") is None
    assert store.get(None) is None


def test_an_expired_handle_returns_nothing(monkeypatch):
    store = _PendingCliParams()
    now = [1000.0]
    monkeypatch.setattr(tokens_controller.time, "monotonic", lambda: now[0])
    handle = store.put(PARAMS)
    now[0] += store.TTL_SECONDS + 1
    assert store.get(handle) is None


def test_expired_entries_are_purged_on_the_next_put(monkeypatch):
    store = _PendingCliParams()
    now = [1000.0]
    monkeypatch.setattr(tokens_controller.time, "monotonic", lambda: now[0])
    store.put(PARAMS)
    store.put(PARAMS)
    now[0] += store.TTL_SECONDS + 1
    store.put(PARAMS)
    assert len(store._items) == 1


def test_the_store_is_bounded_and_drops_the_oldest(monkeypatch):
    monkeypatch.setattr(_PendingCliParams, "MAX_ENTRIES", 3)
    store = _PendingCliParams()
    handles = [store.put(PARAMS) for _ in range(5)]
    assert len(store._items) == 3
    assert store.get(handles[0]) is None
    assert store.get(handles[1]) is None
    assert store.get(handles[4]) == PARAMS

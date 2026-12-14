#!/usr/bin/env python3
"""The FastAPI routes serve every operation in the OpenAPI spec.

The move from Connexion to FastAPI rewrote the routes by hand, and two delete
paths drifted from the spec: /tokens/delete became /tokens and
/tokens/delete/{token_hash} became /tokens/{token_hash}. Clients written
against the spec (fabrictestbed's CredmgrClient) got 404. These tests resolve
each spec operation against the router, in the order FastAPI tries the routes.
"""
import os
import re
from unittest import mock

import pytest
import yaml

from fabric_cm.db.db_api import DbApi

# Importing the core package creates the schema, which needs a live database.
with mock.patch.object(DbApi, "create_db"):
    from fabric_cm.credmgr.swagger_server import routes

SPEC = os.path.join(os.path.dirname(routes.__file__), "swagger", "swagger.yaml")
METHODS = {"get", "post", "put", "patch", "delete"}


def spec_operations():
    with open(SPEC) as fh:
        paths = yaml.safe_load(fh)["paths"]
    return sorted((m.upper(), p) for p, ops in paths.items() for m in ops if m in METHODS)


def concrete(path: str) -> str:
    """A request path for a templated spec path, e.g. /tokens/delete/{token_hash} -> /tokens/delete/abc123."""
    return re.sub(r"\{[^}]+\}", "abc123", path)


def first_match(method: str, path: str):
    """The route FastAPI would dispatch to: the first, in registration order, that matches."""
    for route in routes.router.routes:
        if method in getattr(route, "methods", set()) and route.path_regex.match(path):
            return route
    return None


def resolve(method: str, path: str):
    route = first_match(method, path)
    return route.endpoint if route is not None else None


@pytest.mark.parametrize("method,path", spec_operations())
def test_every_spec_operation_has_its_own_route(method, path):
    route = first_match(method, concrete(path))
    assert route is not None, f"{method} {path} is in the spec but has no route"
    # Not shadowed by a templated route, e.g. /tokens/delete taken by /tokens/{token_hash}
    assert route.path == path, f"{method} {path} is served by {route.path}"


@pytest.mark.parametrize("method,path,endpoint", [
    ("DELETE", "/tokens/delete", routes.tokens_delete_delete),
    ("DELETE", "/tokens", routes.tokens_delete_delete),
    ("DELETE", "/tokens/delete/abc123", routes.tokens_delete_token_hash_delete),
    ("DELETE", "/tokens/abc123", routes.tokens_delete_token_hash_delete),
])
def test_delete_paths_reach_the_right_handler(method, path, endpoint):
    # /tokens/delete must reach delete-all, not delete-one with token_hash="delete"
    assert resolve(method, path) is endpoint

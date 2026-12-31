#!/usr/bin/env python3
# MIT License
#
# Copyright (c) 2020 FABRIC Testbed
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
#
# Author Komal Thareja (kthare10@renci.org)
"""
Module responsible for handling Credmgr REST API logic
"""

import base64
import enum
import hashlib
import uuid
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import List, Dict, Any, Tuple

import jwt
import requests
from jwt import ExpiredSignatureError
from oauthlib.oauth2 import OAuth2Error
from requests_oauthlib import OAuth2Session

from . import DB_OBJ
from fabric_cm.credmgr.config import CONFIG_OBJ
from fabric_cm.credmgr.logging import LOG, log_event
from fabric_cm.credmgr.token.token_encoder import TokenEncoder
from fabric_cm.credmgr.swagger_server import jwt_validator, signing_keys
from fss_utils.jwt_manager import JWTManager, ValidateCode

from http.client import INTERNAL_SERVER_ERROR, NOT_FOUND, BAD_REQUEST, UNAUTHORIZED, FORBIDDEN, CONFLICT

from fabric_cm.credmgr.external_apis.core_api import ProjectAccessError
from fabric_cm.credmgr.external_apis.litellm_api import LiteLLMApi, LiteLLMApiError
from ..common.utils import Utils

# Maximum token lifetime: 9 weeks i.e. 1512 hours
MAX_TOKEN_LIFETIME_IN_HOURS = 1512

# Agent tokens (secure-agents spec 05 A4, minimal step). Claim names are
# namespaced away from `scope`, which already carries "resource" or "service".
AGENT_ACTOR = "agent"
CLAIM_ACTOR = "actor"
CLAIM_JTI = "jti"
CLAIM_PARENT = "parent"
CLAIM_AGENT_SCOPE = "agent_scope"
AGENT_SCOPE_SLICES = "slices"
AGENT_SCOPE_NEW = "new"
MAX_AGENT_SCOPE_SLICES = 100
# Below this the token would expire before an agent could use it
MIN_AGENT_TOKEN_SECONDS = 60
# Claims of the parent token that are not carried over to an agent token
AGENT_DROPPED_CLAIMS = ("iat", "exp", "nbf", "jti", "id_token", CLAIM_ACTOR, CLAIM_PARENT, CLAIM_AGENT_SCOPE)


# Defined in common.exceptions so the response layer can import it without
# pulling in the database. Re-exported here because every raise site imports it
# from this module.
from fabric_cm.credmgr.common.exceptions import OAuthCredMgrError  # noqa: F401


class TokenState(Enum):
    Nascent = enum.auto()
    Valid = enum.auto()
    Refreshed = enum.auto()
    Revoked = enum.auto()
    Expired = enum.auto()

    def __str__(self):
        return self.name

    @classmethod
    def list_values(cls) -> List[int]:
        return list(map(lambda c: c.value, cls))

    @classmethod
    def list_names(cls) -> List[str]:
        return list(map(lambda c: c.name, cls))

    @staticmethod
    def translate_list(states: List[str]) -> List[int] or None:
        if states is None or len(states) == 0:
            return states

        incoming_states = list(map(lambda x: x.lower(), states))

        result = TokenState.list_values()

        for s in TokenState:
            if s.name.lower() not in incoming_states:
                result.remove(s.value)

        return result


class OAuthCredMgr:
    """
    Credential Manager class responsible for handling various operations supported by REST APIs
    It also provides support for scanning and cleaning up of expired tokens and key files.
    """
    ID_TOKEN = "id_token"
    REFRESH_TOKEN = "refresh_token"
    CREATED_AT = "created_at"
    EXPIRES_AT = "expires_at"
    TOKEN_HASH = "token_hash"
    TOKEN_SHA256 = "token_sha256"
    COMMENT = "comment"
    STATE = "state"
    CREATED_FROM = "created_from"
    ERROR = "error"
    CLIENT_ID = "client_id"
    CLIENT_SECRET = "client_secret"
    REVOKE_URI = "revoke_uri"
    TOKEN_URI = "token_uri"
    UTF_8 = "utf-8"
    TIME_FORMAT = "%Y-%m-%d %H:%M:%S %z"
    COOKIE = "cookie"
    UUID = "uuid"
    EMAIL = "email"
    PROJECTS = "projects"

    def __init__(self):
        self.log = LOG

    @staticmethod
    def __generate_token_hash(*, token: str) -> str:
        """
        Generate a PBKDF2-HMAC-SHA256 fingerprint for a high-entropy token.

        Uses a server-side secret (vouch secret) as a fixed salt so the output
        is deterministic and can be used as a database lookup key. The iteration
        count adds computational cost, making offline brute-force impractical
        even if the database is compromised.

        @param token token string
        @return hex digest of the PBKDF2-HMAC-SHA256 derivation
        """
        salt = CONFIG_OBJ.get_vouch_secret().encode('utf-8')
        dk = hashlib.pbkdf2_hmac('sha256', token.encode('utf-8'), salt, iterations=100_000)
        return dk.hex()

    @staticmethod
    def compute_token_sha256(*, token: str) -> str:
        """
        sha256 hex of a token, as published in the revoke list.

        Core API, Artifact Manager, Publication Tracker, the Orchestrator and
        Ceph all check a bearer token against the revoke list by computing
        hashlib.sha256(token.encode()).hexdigest(). That is the contract; do not
        salt or stretch this value.

        @param token compact JWS exactly as handed out
        @return hex digest
        """
        return hashlib.sha256(token.encode('utf-8')).hexdigest()

    @staticmethod
    def __check_token_size(*, token: str, advice: str):
        """
        Refuse a token too long to be carried in an Authorization header.

        Checked on the signed token, because the signature's size depends on
        the signing algorithm. Call it before anything is recorded: a refused
        token leaves no row and no event.

        @param token compact JWS as it would be handed out
        @param advice what the caller can do to get a smaller token
        """
        max_size = CONFIG_OBJ.get_max_token_size()
        if len(token) > max_size:
            raise OAuthCredMgrError(f"CredMgr: the token would be {len(token)} characters long, over the "
                                    f"{max_size} allowed; services would refuse it as too large. {advice}",
                                    http_error_code=BAD_REQUEST)

    def __generate_token_and_save_info(self, ci_logon_id_token: str, scope: str, remote_addr: str,
                                       comment: str = None, cookie: str = None, lifetime: int = 4,
                                       refresh: bool = False, project_id: str = None,
                                       project_name: str = None) -> Dict[str, str]:
        """
        Generate Fabric Token and save the corresponding meta information in the database
        @param ci_logon_id_token    CI logon Identity Token
        @param project_id           Project Id
        @param project_name         Project Name
        @param scope                Token scope; allowed values (cf, mf, all)
        @param remote_addr          Remote Address
        @param comment              Comment
        @param cookie               Vouch Cookie
        @param lifetime             Token lifetime in hours; default 1 hour; max is 9 weeks i.e. 1512 hours
        @param refresh              Flag indicating if token was refreshed (True) or created new (False)
        """
        if project_name is None and project_id is None:
            raise OAuthCredMgrError(f"CredMgr: Either Project ID: '{project_id}' or Project Name'{project_name}' "
                                    f"must be specified")

        self.log.debug("CILogon Token received (redacted for security)")

        # validate the token
        if jwt_validator is not None:
            if cookie is not None:
                # SECURITY NOTE: The CILogon ID token from the vouch cookie has
                # member_of stripped, breaking the CILogon signature. The vouch
                # cookie's own JWT signature IS verified in the auth decorator,
                # so the PIdToken integrity is transitively protected.
                LOG.info("Decoding CI Logon token from cookie (CILogon signature not verified; vouch cookie is verified)")
                claims_or_exception = jwt.decode(ci_logon_id_token, options={"verify_signature": False})
                code = ValidateCode.VALID
            else:
                LOG.info("Validating CI Logon token")
                code, claims_or_exception = jwt_validator.validate_jwt(token=ci_logon_id_token)
            if code is not ValidateCode.VALID:
                LOG.error(f"Unable to validate provided token: {code}/{claims_or_exception}")
                raise claims_or_exception

            # TokenEncoder refuses this too; said here so the caller is told why
            sub = claims_or_exception.get("sub")
            if not isinstance(sub, str) or not sub.strip():
                raise OAuthCredMgrError("CredMgr: the identity token carries no subject (sub); "
                                        "a token cannot be issued from it", http_error_code=BAD_REQUEST)

            # Create an encoder
            token_encoder = TokenEncoder(id_token=ci_logon_id_token, idp_claims=claims_or_exception,
                                         project_id=project_id, project_name=project_name,
                                         scope=scope, cookie=cookie)

            # convert lifetime to seconds
            validity = lifetime * 3600
            signing_key = signing_keys.active

            # token timestamps
            created_at = datetime.now(timezone.utc)
            expires_at = created_at + timedelta(hours=lifetime)

            # create/encode the token
            token = token_encoder.encode(private_key=signing_key.private_key_file, validity_in_seconds=validity,
                                         kid=signing_key.kid, pass_phrase=signing_key.pass_phrase,
                                         algorithm=signing_key.alg)

            if str(token_encoder.project_id).lower() == "all":
                advice = "Request a token for a specific project instead of all projects."
            else:
                advice = "Contact the FABRIC administrators."
            self.__check_token_size(token=token, advice=advice)

            # CM's own key for the token, used by revoke, delete and get
            token_hash = self.__generate_token_hash(token=token)
            # What the services that enforce revocation compute from the bearer
            # token: sha256 of the exact compact JWS returned below as id_token
            token_sha256 = self.compute_token_sha256(token=token)

            state = TokenState.Valid
            action = "create"
            if refresh:
                state = TokenState.Refreshed
                comment = "Refreshed via API"
                action = "refresh"

            if comment is None:
                comment = "Created via GUI"

            # Delete any expired tokens
            self.delete_expired_tokens(user_email=token_encoder.claims.get(self.EMAIL),
                                       user_id=token_encoder.claims.get(self.UUID))

            # Add token meta info to the database
            DB_OBJ.add_token(user_id=token_encoder.claims.get(self.UUID),
                             user_email=token_encoder.claims.get(self.EMAIL),
                             project_id=token_encoder.project_id, token_hash=token_hash, created_at=created_at,
                             expires_at=expires_at, state=state.value, created_from=remote_addr,
                             comment=comment, token_sha256=token_sha256)

            log_event(token_hash=token_hash, action=action, project_id=token_encoder.project_id,
                      user_id=token_encoder.claims.get(self.UUID), user_email=token_encoder.claims.get(self.EMAIL))

            return {self.TOKEN_HASH: token_hash,
                    self.CREATED_AT: created_at.strftime(OAuthCredMgr.TIME_FORMAT),
                    self.EXPIRES_AT: expires_at.strftime(OAuthCredMgr.TIME_FORMAT),
                    self.STATE: str(state),
                    self.COMMENT: comment,
                    self.CREATED_FROM: remote_addr,
                    self.ID_TOKEN: token}
        else:
            LOG.warning("JWT Token validator not initialized, skipping validation")

    def create_token(self, project_id: str, project_name: str, scope: str, ci_logon_id_token: str, refresh_token: str,
                     remote_addr: str, user_email: str, comment: str = None, cookie: str = None,
                     lifetime: int = 4) -> dict:
        """
        Generates key file and return authorization url for user to
        authenticate itself and also returns user id

        @param project_id: Project Id of the project for which token is requested, by default it is set to 'all'
        @param project_name: Project Name
        @param scope: Scope of the requested token, by default it is set to 'all'
        @param ci_logon_id_token: CI logon Identity Token
        @param refresh_token: Refresh Token
        @param remote_addr: Remote Address
        @param user_email: User's email
        @param comment: Comment
        @param cookie: Vouch Proxy Cookie
        @param lifetime: Token lifetime in hours default(1 hour)

        @returns dict containing id_token and refresh_token
        @raises Exception in case of error
        """

        self.validate_scope(scope=scope)

        if lifetime is None or lifetime < 1 or lifetime > MAX_TOKEN_LIFETIME_IN_HOURS:
            raise OAuthCredMgrError(f"CredMgr: Token lifetime must be between 1 and "
                                    f"{MAX_TOKEN_LIFETIME_IN_HOURS} hours!", http_error_code=BAD_REQUEST)

        if project_name is None and project_id is None:
            raise OAuthCredMgrError(f"CredMgr: Either Project ID: '{project_id}' or Project Name'{project_name}' "
                                    f"must be specified")

        if scope is None:
            raise OAuthCredMgrError("CredMgr: Missing required parameter 'scope'!")

        if project_id is None:
            project_id = Utils.get_project_id(project_name=project_name, cookie=cookie)

        short = Utils.is_short_lived(lifetime_in_hours=lifetime)
        LOG.info(f"Token lifetime: {lifetime} short: {short}")

        if not short:
            long_lived_tokens = self.get_active_long_lived_tokens(project_id=project_id, user_email=user_email)
            if len(long_lived_tokens) >= CONFIG_OBJ.get_max_llt_per_project():
                raise OAuthCredMgrError(f"User: {user_email} already has {CONFIG_OBJ.get_max_llt_per_project()} "
                                        f"long lived tokens")

        # Generate the Token
        result = self.__generate_token_and_save_info(ci_logon_id_token=ci_logon_id_token, project_id=project_id,
                                                     scope=scope, remote_addr=remote_addr, cookie=cookie,
                                                     lifetime=lifetime, comment=comment, project_name=project_name)

        # Only include refresh token for short lived tokens
        if short:
            result[self.REFRESH_TOKEN] = refresh_token
        return result

    def refresh_token(self, refresh_token: str, project_id: str, project_name: str, scope: str,
                      remote_addr: str, cookie: str = None) -> dict:
        """
        Refreshes a token from CILogon and generates Fabric token using project and scope saved in Database

        @param project_id: Project Id of the project for which token is requested, by default it is set to 'all'
        @param project_name: Project Name
        @param scope: Scope of the requested token, by default it is set to 'all'
        @param refresh_token: Refresh Token
        @param remote_addr: Remote IP
        @param cookie: Vouch Proxy Cookie
        @returns dict containing id_token and refresh_token

        @raises Exception in case of error
        """
        if project_name is None and project_id is None:
            raise OAuthCredMgrError(f"CredMgr: Either Project ID: '{project_id}' or Project Name'{project_name}' "
                                    f"must be specified")

        self.validate_scope(scope=scope)

        if OAuth2Session is None or refresh_token is None:
            raise ImportError("No module named OAuth2Session or refresh_token not provided")

        provider = CONFIG_OBJ.get_oauth_provider()
        providers = CONFIG_OBJ.get_providers()

        refresh_token_dict = {self.REFRESH_TOKEN: refresh_token}
        self.log.debug("Incoming refresh_token received (redacted for security)")

        # refresh the token (provides both new refresh and access tokens)
        oauth_client = OAuth2Session(providers[provider][self.CLIENT_ID], token=refresh_token_dict)
        try:
            new_token = oauth_client.refresh_token(providers[provider][self.TOKEN_URI],
                                                   client_id=providers[provider][self.CLIENT_ID],
                                                   client_secret=providers[provider][self.CLIENT_SECRET])
        except OAuth2Error as e:
            # The identity provider answered and refused this refresh token.
            # CILogon reports an unknown or already used token as
            # "server_error", so the code is passed on rather than interpreted.
            self.log.error(f"Identity provider refused the refresh token: {type(e).__name__}")
            raise OAuthCredMgrError(
                f"The refresh token was not accepted by the identity provider ({e.error}). "
                f"It is expired or has already been used; log in again to get a new token.",
                http_error_code=UNAUTHORIZED)

        # If the provider rotated the refresh token, the caller gets the new
        # one back whatever else is missing from the reply.
        new_refresh_token = new_token.pop(self.REFRESH_TOKEN, None)
        id_token = new_token.pop(self.ID_TOKEN, None)
        if new_refresh_token is None or id_token is None:
            self.log.error("No refresh or id token returned")
            raise OAuthCredMgrError("No refresh or id token returned", refresh_token=new_refresh_token)
        self.log.debug("New refresh_token obtained (redacted for security)")

        # From here on the caller's refresh token is spent. Whatever goes
        # wrong, the error carries the new one so the caller can try again
        # (for instance with another project) without logging in.
        try:
            result = self.__generate_token_and_save_info(ci_logon_id_token=id_token, project_id=project_id,
                                                         project_name=project_name, scope=scope,
                                                         cookie=cookie, refresh=True, remote_addr=remote_addr)
            result[self.REFRESH_TOKEN] = new_refresh_token
            return result
        except ProjectAccessError as e:
            self.log.error(f"Token refused for the requested project: {e}")
            raise OAuthCredMgrError(str(e), http_error_code=FORBIDDEN, refresh_token=new_refresh_token)
        except OAuthCredMgrError as e:
            # Already written for the caller and carrying its own status, such
            # as a token refused for its size. Keep both; add the refresh token.
            self.log.error(f"Token refused after refresh: {e}")
            raise OAuthCredMgrError(str(e), http_error_code=e.get_http_error_code(),
                                    refresh_token=new_refresh_token)
        except Exception as e:
            self.log.error(f"Exception error while generating Fabric Token: {e}")
            self.log.error("Failed generating the token after refresh")
            exception_string = str(e)
            if "could not be associated with a pending flow" in exception_string:
                exception_string = "Specified refresh token is expired and can not be found in the database."
            raise OAuthCredMgrError(f"error: {exception_string}", refresh_token=new_refresh_token)

    def revoke_token(self, refresh_token: str):
        """
        Revoke a refresh token

        @returns dictionary containing status of the operation
        @raises Exception in case of error
        """
        if OAuth2Session is None or refresh_token is None:
            raise ImportError("No module named OAuth2Session or revoke_token not provided")

        provider = CONFIG_OBJ.get_oauth_provider()
        providers = CONFIG_OBJ.get_providers()

        auth = providers[provider][self.CLIENT_ID] + ":" + providers[provider][self.CLIENT_SECRET]
        encoded_auth = base64.b64encode(bytes(auth, self.UTF_8))

        headers = {
            'Accept': 'application/json',
            'Content-Type': 'application/x-www-form-urlencoded',
            'Authorization': 'Basic ' + str(encoded_auth, self.UTF_8)
        }

        data = f"token={refresh_token}&token_type_hint=refresh_token"

        response = requests.post(providers[provider][self.REVOKE_URI], headers=headers, data=data)
        self.log.debug("Response Status=%d", response.status_code)
        self.log.debug("Response Reason=%s", response.reason)
        self.log.debug("Response content=%s", response.content)
        self.log.debug(str(response.content, self.UTF_8))
        if response.status_code != 200:
            raise OAuthCredMgrError("Refresh token could not be revoked!")

    def revoke_identity_token(self, token_hash: str, cookie: str, user_email: str = None, project_id: str = None,
                              token: str = None):
        """
         Revoke a fabric identity token

         :param token_hash: Token's hash
         :type token_hash: str
         :param user_email: User's email
         :type user_email: str
         :param cookie: Cookie
         :type cookie: str
         :param token: Token
         :type token: str

         @returns dictionary containing status of the operation
         @raises Exception in case of error
         """
        if user_email is None and token_hash is None:
            raise OAuthCredMgrError(f"User Id/Email or Token Hash required")

        # Facility Operator query all tokens; otherwise query only this user's tokens
        if Utils.is_facility_operator(cookie=cookie, token=token):
            scope = {}
        else:
            scope = {"user_email": user_email, "project_id": project_id}

        tokens = self.get_tokens(token_hash=token_hash, **scope)
        # Clients that hash the token themselves (fabrictestbed's TokenManager,
        # fabric-cli --tokenhash) send sha256(token), not CM's PBKDF2 token_hash.
        # Accept that too, with the same scoping. Tokens issued before
        # token_sha256 existed can only be found by token_hash.
        if (tokens is None or len(tokens) == 0) and token_hash is not None:
            tokens = self.get_tokens(token_sha256=token_hash, **scope)

        if tokens is None or len(tokens) == 0:
            raise OAuthCredMgrError(http_error_code=NOT_FOUND,
                                    message=f"Token# {token_hash} not found!")

        # Rows are keyed by token_hash, whichever hash the caller sent
        if token_hash is not None:
            token_hash = tokens[0].get(self.TOKEN_HASH)
        if tokens[0].get(self.STATE) == str(TokenState.Revoked):
            LOG.info(f"Token {token_hash} for user {tokens[0].get('user_email')}/{tokens[0].get('user_id')} "
                     f"is already revoked!")
        else:
            DB_OBJ.update_token(token_hash=token_hash, state=TokenState.Revoked.value)

            log_event(token_hash=token_hash, action="revoke", project_id=tokens[0].get('project_id'),
                      user_id=tokens[0].get('user_id'), user_email=tokens[0].get('user_email'))

        self.__revoke_agent_tokens(parent_token_hash=tokens[0].get(self.TOKEN_HASH))

    def __revoke_agent_tokens(self, *, parent_token_hash: str, user_email: str = None, user_id: str = None):
        """
        Revoke every agent token derived from a token. Runs even when the parent
        was already revoked, so a cascade interrupted earlier is completed.
        @param parent_token_hash token_hash of the parent token
        @param user_email if given, only that user's agent tokens
        @param user_id if given, only that user's agent tokens
        """
        if parent_token_hash is None:
            return
        children = DB_OBJ.get_tokens(parent_token_hash=parent_token_hash, user_email=user_email,
                                     user_id=user_id, offset=None, limit=None)
        for child in children:
            if child.get(self.STATE) == TokenState.Revoked.value:
                continue
            DB_OBJ.update_token(token_hash=child.get(self.TOKEN_HASH), state=TokenState.Revoked.value)
            log_event(token_hash=child.get(self.TOKEN_HASH), action="revoke_agent",
                      project_id=child.get('project_id'), user_id=child.get('user_id'),
                      user_email=child.get('user_email'))

    @staticmethod
    def __validate_agent_slices(slices: List[str]) -> List[str]:
        """
        Check the slice scope of an agent token: "new" (slices the agent creates)
        or slice UUIDs. Returns them de-duplicated, in the order given.
        """
        if not slices:
            raise OAuthCredMgrError("CredMgr: an agent token needs at least one slice in its scope",
                                    http_error_code=BAD_REQUEST)
        result = []
        for s in slices:
            s = str(s).strip()
            if s != AGENT_SCOPE_NEW:
                try:
                    s = str(uuid.UUID(s))
                except ValueError:
                    raise OAuthCredMgrError(f"CredMgr: slice scope entry '{s}' is neither "
                                            f"'{AGENT_SCOPE_NEW}' nor a slice UUID", http_error_code=BAD_REQUEST)
            if s not in result:
                result.append(s)
        if len(result) > MAX_AGENT_SCOPE_SLICES:
            raise OAuthCredMgrError(f"CredMgr: an agent token may name at most {MAX_AGENT_SCOPE_SLICES} slices",
                                    http_error_code=BAD_REQUEST)
        return result

    def create_agent_token(self, *, parent_token: str, parent_claims: dict, slices: List[str],
                           lifetime: int = 4, comment: str = None, remote_addr: str = None) -> Dict[str, str]:
        """
        Mint an agent token from a user's token (secure-agents spec 05 A4, minimal step).

        The agent token carries the parent's identity and project claims, so the
        services that accept FABRIC tokens today accept it unchanged, plus:
          actor: "agent"
          jti: a fresh id
          parent: sha256 of the parent token (the hash on the revoke list)
          agent_scope: {"slices": ["new" | <slice uuid>, ...]}
        It expires no later than the parent, gets no refresh token, and is revoked
        when the parent is. Nothing enforces agent_scope until the Orchestrator does.

        @param parent_token the user's FABRIC token, already validated by the caller
        @param parent_claims its verified claims
        @param slices the slice scope: "new" and/or slice UUIDs
        @param lifetime requested lifetime in hours; capped at the parent's expiry
        @param comment comment
        @param remote_addr remote address
        @return the token record and the token itself, as for create_token
        """
        if parent_claims.get(CLAIM_ACTOR) == AGENT_ACTOR:
            raise OAuthCredMgrError("CredMgr: an agent token cannot mint another agent token",
                                    http_error_code=FORBIDDEN)

        max_lifetime = CONFIG_OBJ.get_agent_token_max_lifetime()
        if lifetime is None or lifetime < 1 or lifetime > max_lifetime:
            raise OAuthCredMgrError(f"CredMgr: agent token lifetime must be between 1 and {max_lifetime} hours",
                                    http_error_code=BAD_REQUEST)

        slices = self.__validate_agent_slices(slices)

        projects = parent_claims.get(self.PROJECTS) or []
        project_id = projects[0].get(self.UUID) if projects else None
        if project_id is None:
            raise OAuthCredMgrError("CredMgr: the parent token names no project", http_error_code=BAD_REQUEST)

        parent_sub = parent_claims.get("sub")
        if not isinstance(parent_sub, str) or not parent_sub.strip():
            raise OAuthCredMgrError("CredMgr: the parent token has no subject (sub)", http_error_code=BAD_REQUEST)

        parent_exp = parent_claims.get("exp")
        if parent_exp is None:
            raise OAuthCredMgrError("CredMgr: the parent token has no expiry", http_error_code=BAD_REQUEST)

        created_at = datetime.now(timezone.utc)
        now_ts = int(created_at.timestamp())
        # The signer reads its own clock a moment later and rounds down; the margin
        # keeps the agent token's exp at or before the parent's
        validity = min(int(parent_exp) - 2, now_ts + lifetime * 3600) - now_ts
        if validity < MIN_AGENT_TOKEN_SECONDS:
            raise OAuthCredMgrError("CredMgr: the parent token expires too soon to mint an agent token",
                                    http_error_code=BAD_REQUEST)

        claims = {k: v for k, v in parent_claims.items() if k not in AGENT_DROPPED_CLAIMS}
        claims[CLAIM_ACTOR] = AGENT_ACTOR
        claims[CLAIM_JTI] = str(uuid.uuid4())
        claims[CLAIM_PARENT] = self.compute_token_sha256(token=parent_token)
        claims[CLAIM_AGENT_SCOPE] = {AGENT_SCOPE_SLICES: slices}

        signing_key = signing_keys.active
        code, token_or_exception = JWTManager.encode_and_sign_with_private_key(
            validity=validity, claims=claims, private_key_file_name=signing_key.private_key_file,
            pass_phrase=signing_key.pass_phrase, kid=signing_key.kid, algorithm=signing_key.alg)
        if code != ValidateCode.VALID:
            LOG.error(f"Failed to encode the agent token: {token_or_exception}")
            raise OAuthCredMgrError("CredMgr: failed to sign the agent token")
        token = token_or_exception

        self.__check_token_size(token=token, advice="Name fewer slices, or mint the agent token from a token "
                                                    "issued for a single project.")

        expires_at = datetime.fromtimestamp(claims["exp"], tz=timezone.utc)
        token_hash = self.__generate_token_hash(token=token)
        if comment is None:
            comment = "Agent token"

        parent_token_hash = self.__generate_token_hash(token=parent_token)
        DB_OBJ.add_token(user_id=claims.get(self.UUID), user_email=claims.get(self.EMAIL),
                         project_id=project_id, token_hash=token_hash, created_at=created_at,
                         expires_at=expires_at, state=TokenState.Valid.value,
                         created_from=remote_addr or "unknown",
                         comment=comment, token_sha256=self.compute_token_sha256(token=token),
                         actor=AGENT_ACTOR, parent_token_hash=parent_token_hash)

        # The parent was valid when the request was authenticated, but a revoke
        # may have run since, and its cascade may have looked for children before
        # this row existed. Re-read the parent now that the row is written: either
        # that cascade sees this row, or this read sees the revoked parent.
        parents = DB_OBJ.get_tokens(token_hash=parent_token_hash, offset=None, limit=None)
        if not parents or parents[0].get(self.STATE) not in (TokenState.Valid.value, TokenState.Refreshed.value):
            DB_OBJ.update_token(token_hash=token_hash, state=TokenState.Revoked.value)
            log_event(token_hash=token_hash, action="revoke_agent", project_id=project_id,
                      user_id=claims.get(self.UUID), user_email=claims.get(self.EMAIL))
            raise OAuthCredMgrError("CredMgr: the parent token was revoked while the agent token was being minted",
                                    http_error_code=UNAUTHORIZED)

        log_event(token_hash=token_hash, action="create_agent", project_id=project_id,
                  user_id=claims.get(self.UUID), user_email=claims.get(self.EMAIL))

        return {self.TOKEN_HASH: token_hash,
                self.CREATED_AT: created_at.strftime(OAuthCredMgr.TIME_FORMAT),
                self.EXPIRES_AT: expires_at.strftime(OAuthCredMgr.TIME_FORMAT),
                self.STATE: str(TokenState.Valid),
                self.COMMENT: comment,
                self.CREATED_FROM: remote_addr,
                self.ID_TOKEN: token}

    def get_token_revoke_list(self, project_id: str, user_email: str = None, user_id: str = None) -> List[str]:
        """Get token revoke list i.e. list of revoked identity token hashes

        Get token revoke list i.e. list of revoked identity token hashes for a user in a project  # noqa: E501

        :param project_id: Project identified by universally unique identifier
        :type project_id: str
        :param user_email: User's email
        :type user_email: str
        :param user_id: User identified by universally unique identifier
        :type user_id: str

        @return list of sha256 hex digests of the revoked tokens, as the services checking them compute it
        """
        result = []

        tokens = self.get_tokens(project_id=project_id, user_email=user_email, user_id=user_id,
                                 states=[str(TokenState.Revoked)], query_all=True, limit=None)
        if tokens is None:
            return result
        for t in tokens:
            # Publish sha256(token), not token_hash: the consumers hash the
            # bearer token with plain sha256 and could never match a PBKDF2.
            # Rows from before token_sha256 existed have no value and cannot
            # get one, as the token is not stored. They are left out and age
            # out within MAX_TOKEN_LIFETIME_IN_HOURS.
            token_sha256 = t.get(self.TOKEN_SHA256)
            if token_sha256:
                result.append(token_sha256)
        return result

    def get_tokens(self, *, user_id: str = None, user_email: str = None, project_id: str = None, token_hash: str = None,
                   expires: datetime = None, states: List[str] = None, offset: int = 0,
                   limit: int = 5, query_all: bool = False, token_sha256: str = None) -> List[Dict[str, Any]]:
        """
        Get Tokens
        @return list of tokens
        """
        if not query_all and project_id is None and user_id is None and user_email is None and token_hash is None \
                and token_sha256 is None:
            raise OAuthCredMgrError(f"User Id/Email/Token Hash or Project Id required")

        self.delete_expired_tokens(user_email=user_email, user_id=user_id)
        tokens = DB_OBJ.get_tokens(user_id=user_id, user_email=user_email, project_id=project_id,
                                   token_hash=token_hash, expires=expires,
                                   states=TokenState.translate_list(states=states),
                                   offset=offset, limit=limit, token_sha256=token_sha256)
        now = datetime.now(timezone.utc)
        # Change the state from integer value to string
        for t in tokens:
            state = TokenState(t[self.STATE])
            if t.get(self.EXPIRES_AT) < now:
                state = TokenState.Expired
            t[self.STATE] = str(state)

        return tokens

    def get_active_long_lived_tokens(self, *, project_id: str, user_email: str) -> List[Dict[str, Any]]:
        """
        Get the user's long lived tokens for a project that still count towards the per project limit,
        i.e. excluding revoked, expired and short lived tokens
        @param project_id project id
        @param user_email user email
        @return list of tokens
        """
        active_states = [str(TokenState.Nascent), str(TokenState.Valid), str(TokenState.Refreshed)]
        tokens = self.get_tokens(project_id=project_id, user_email=user_email, states=active_states, limit=None)
        result = []
        for t in tokens:
            if t.get(self.STATE) == str(TokenState.Expired):
                continue
            lifetime_in_hours = (t.get(self.EXPIRES_AT) - t.get(self.CREATED_AT)).total_seconds() / 3600
            if Utils.is_short_lived(lifetime_in_hours=lifetime_in_hours):
                continue
            result.append(t)
        return result

    @staticmethod
    def validate_scope(scope: str):
        allowed_scopes = CONFIG_OBJ.get_allowed_scopes()
        if scope not in allowed_scopes:
            raise OAuthCredMgrError(f"Scope {scope} is not allowed! Allowed scope values: {allowed_scopes}")

    @staticmethod
    def __is_revoked_and_unexpired(token: Dict[str, Any], now: datetime) -> bool:
        """
        True for a row that must stay in the table: the revoke list is built
        from the rows, so a revoked token keeps its row until it expires.
        @param token row as returned by DB_OBJ.get_tokens (state as an int)
        @param now current time
        """
        if token.get(OAuthCredMgr.STATE) != TokenState.Revoked.value:
            return False
        expires_at = token.get(OAuthCredMgr.EXPIRES_AT)
        # No expiry on record: keep it, the safe side
        return expires_at is None or expires_at >= now

    def delete_tokens(self, user_email: str = None, user_id: str = None,
                      token_hash: str = None) -> Tuple[int, int]:
        """
        Delete tokens. Revoked tokens that have not expired are kept until they
        expire, so they stay on the revoke list.

        Agent tokens are revoked, never just deleted, while they are live: a live
        agent token being deleted is revoked, and so are the agent tokens of
        every token deleted. Both are then kept as revoked rows until they
        expire, like any other revoked token.

        A token's agent tokens are looked up after its own row is removed. An
        agent token minted concurrently is then either found here, or its mint
        finds the parent gone and revokes it (see create_agent_token).
        @param user_id user uuid
        @param user_email user email
        @param token_hash token hash
        @return (number of tokens deleted, number of revoked tokens kept)
        @raises OAuthCredMgrError (409) if token_hash names a revoked token that has not expired
        """
        tokens = DB_OBJ.get_tokens(user_email=user_email, user_id=user_id, token_hash=token_hash, limit=None)
        if tokens is None:
            return 0, 0

        now = datetime.now(timezone.utc)
        for t in tokens:
            if t.get('actor') == AGENT_ACTOR and t.get(self.STATE) != TokenState.Revoked.value and \
                    (t.get(self.EXPIRES_AT) is None or t.get(self.EXPIRES_AT) >= now):
                DB_OBJ.update_token(token_hash=t.get(self.TOKEN_HASH), state=TokenState.Revoked.value)
                log_event(token_hash=t.get(self.TOKEN_HASH), action="revoke_agent", project_id=t.get('project_id'),
                          user_id=t.get('user_id'), user_email=t.get('user_email'))
        # Re-read: the revokes above changed the state of some of these rows
        tokens = DB_OBJ.get_tokens(user_email=user_email, user_id=user_id, token_hash=token_hash, limit=None)

        deleted = 0
        kept = []
        for t in tokens:
            if self.__is_revoked_and_unexpired(t, now):
                kept.append(t)
            else:
                DB_OBJ.remove_token(token_hash=t.get(self.TOKEN_HASH))
                deleted += 1
                log_event(token_hash=t.get(self.TOKEN_HASH), action="delete", project_id=t.get('project_id'),
                          user_id=t.get('user_id'), user_email=t.get('user_email'))
            # After the removal above, never before it
            self.__revoke_agent_tokens(parent_token_hash=t.get(self.TOKEN_HASH))

        # The row may already be gone because an earlier delete removed it and
        # then failed while revoking its agent tokens. Finish that cascade, so
        # retrying the delete is enough. Scoped to the caller's own tokens by the
        # same owner filters as the delete, and skipped when there are none.
        if token_hash is not None and not tokens and (user_email is not None or user_id is not None):
            self.__revoke_agent_tokens(parent_token_hash=token_hash, user_email=user_email, user_id=user_id)

        if token_hash is not None and len(kept):
            expires_at = kept[0].get(self.EXPIRES_AT)
            until = expires_at.strftime(self.TIME_FORMAT) if expires_at is not None else "it expires"
            raise OAuthCredMgrError(http_error_code=CONFLICT,
                                    message=f"Token {token_hash} is revoked and is kept until {until} so that "
                                            f"it stays revoked; it cannot be deleted before then")
        return deleted, len(kept)

    def delete_expired_tokens(self, user_email: str = None, user_id: str = None):
        """
        Delete Expired Tokens
        @param user_id user uuid
        @param user_email user email
        """
        tokens = DB_OBJ.get_tokens(user_email=user_email, user_id=user_id, expires=datetime.now(timezone.utc),
                                   limit=None)
        if tokens is None:
            return

        # Remove the expired tokens
        for t in tokens:
            DB_OBJ.remove_token(token_hash=t.get(self.TOKEN_HASH))
            log_event(token_hash=t.get(self.TOKEN_HASH), action="delete", project_id=tokens[0].get('project_id'),
                      user_id=tokens[0].get('user_id'), user_email=tokens[0].get('user_email'))

    def _ensure_llm_user_and_team(self, llm_api: LiteLLMApi, uuid: str, email: str):
        """
        Ensure user exists in the LLM proxy and is a member of the configured team.
        Creates user if not found, adds to team if not already a member.
        Best-effort: logs warnings on failure but does not block key generation,
        as users may have already been set up via the LLM proxy UI.
        @param llm_api LLM API client instance
        @param uuid FABRIC user UUID
        @param email User's email
        """
        # Step 1: Check if user exists in LLM proxy, create if not
        try:
            llm_api.get_user_info(user_id=uuid)
            LOG.info(f"LLM user {uuid} already exists")
        except LiteLLMApiError:
            try:
                LOG.info(f"Creating LLM user {uuid} ({email})")
                llm_api.create_user(user_id=uuid, user_email=email,
                                        max_budget=CONFIG_OBJ.get_llm_default_max_budget())
            except LiteLLMApiError as e:
                LOG.warning(f"Could not create LLM user {uuid}: {e}")

        # Step 2: Add user to team
        team_id = CONFIG_OBJ.get_llm_team_id()
        try:
            LOG.info(f"Adding LLM user {uuid} to team {team_id}")
            llm_api.add_user_to_team(team_id=team_id, user_id=uuid,
                                         max_budget_in_team=CONFIG_OBJ.get_llm_default_max_budget())
        except LiteLLMApiError as e:
            LOG.warning(f"Could not add user {uuid} to team {team_id}: {e}")

    @staticmethod
    def _llm_key_display_name(key: dict) -> str:
        """
        User-facing name of an LLM key. LiteLLM's key_alias is globally unique
        across all users, so the alias stored in the proxy is namespaced with the
        user UUID and the user-chosen name lives in metadata. Keys created before
        namespacing fall back to the raw alias.
        @param key key record as returned by the LLM proxy
        @return display name or None
        """
        metadata = key.get('metadata') or {}
        return metadata.get('key_name') or key.get('key_alias')

    def create_llm_key(self, cookie: str = None, token: str = None, key_name: str = None,
                       comment: str = None, duration_days: int = 30, models: list = None) -> dict:
        """
        Create an LLM API key for the user.
        Full workflow: verify FABRIC project membership → ensure LLM user → add to team → generate key.
        @param cookie Vouch cookie (browser auth)
        @param token FABRIC id_token (Bearer auth — alternative to cookie)
        @param key_name Human-readable name for the key
        @param comment Comment
        @param duration_days Token duration in days (1-30)
        @return dict with api_key, llm_key_id, key_name, timestamps
        """
        from fabric_cm.credmgr.external_apis.core_api import CoreApi

        core_api = CoreApi(api_server=CONFIG_OBJ.get_core_api_url(), cookie=cookie,
                           cookie_name=CONFIG_OBJ.get_vouch_cookie_name(),
                           cookie_domain=CONFIG_OBJ.get_vouch_cookie_domain_name(),
                           token=token)

        uuid, email = core_api.get_user_id_and_email()

        # Verify user is an active member of the allowed FABRIC project
        allowed_project = CONFIG_OBJ.get_llm_allowed_project()
        projects = core_api.get_user_projects(project_id=allowed_project)

        if not projects:
            raise OAuthCredMgrError(f"User is not a member of project: {allowed_project}")

        project_found = False
        for p in projects:
            if not p.get("active", False):
                continue
            memberships = p.get("memberships", {})
            if memberships.get("is_member") or memberships.get("is_creator") or memberships.get("is_owner"):
                project_found = True
                break

        if not project_found:
            raise OAuthCredMgrError(f"User is not an active member of project: {allowed_project}")

        llm_api = LiteLLMApi(api_server=CONFIG_OBJ.get_llm_url(),
                                 master_key=CONFIG_OBJ.get_llm_api_key())

        # Ensure user exists in LLM proxy and is part of the team
        self._ensure_llm_user_and_team(llm_api, uuid, email)

        # Enforce max active LLM keys per user (limit: 10) and per-user key name uniqueness
        max_llm_keys = 10
        try:
            existing_keys = llm_api.list_keys(user_id=uuid)
            # Filter out expired keys
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc)
            active_count = 0
            active_names = set()
            for k in existing_keys:
                expires_str = k.get('expires')
                if expires_str:
                    try:
                        expires_dt = datetime.fromisoformat(expires_str.replace('Z', '+00:00'))
                        if expires_dt < now:
                            continue
                    except (ValueError, TypeError):
                        pass
                active_count += 1
                name = self._llm_key_display_name(k)
                if name:
                    active_names.add(name)
            if active_count >= max_llm_keys:
                raise OAuthCredMgrError(
                    f"User {email} already has {active_count} active LLM keys "
                    f"(maximum {max_llm_keys}). Please delete unused keys first.")
            if key_name and key_name in active_names:
                raise OAuthCredMgrError(
                    f"An LLM key named '{key_name}' already exists. "
                    f"Key names must be unique; please choose a different name.",
                    http_error_code=BAD_REQUEST)
        except OAuthCredMgrError:
            raise
        except Exception as ex:
            LOG.warning(f"Could not check existing LLM key count for {uuid}: {ex}")

        max_duration = int(CONFIG_OBJ.get_llm_default_duration().rstrip('d'))
        if duration_days is None or duration_days < 1:
            duration_days = max_duration
        if duration_days > max_duration:
            raise OAuthCredMgrError(f"Token duration cannot exceed {max_duration} days")
        duration = f"{duration_days}d"
        max_budget = CONFIG_OBJ.get_llm_default_max_budget()
        team_id = CONFIG_OBJ.get_llm_team_id()

        metadata = {'user_email': email, 'fabric_user_uuid': uuid}

        # LiteLLM enforces key_alias uniqueness globally across all users, so
        # namespace the alias with the user UUID; the user-chosen name is kept
        # in metadata and restored via _llm_key_display_name when listing keys.
        key_alias = f"{key_name}-{uuid}" if key_name else None
        if key_name:
            metadata['key_name'] = key_name

        # Generate the key with team_id so it's associated with the team
        result = llm_api.generate_key(user_id=uuid, user_email=email, team_id=team_id,
                                          key_alias=key_alias, duration=duration,
                                          max_budget=max_budget, metadata=metadata,
                                          models=models)

        api_key = result.get('key')
        llm_key_id = result.get('token')
        expires_at_str = result.get('expires')

        if api_key is None or llm_key_id is None:
            raise OAuthCredMgrError("LLM proxy did not return expected key data")

        api_key_hash = self.__generate_token_hash(token=api_key)
        created_at = datetime.now(timezone.utc)

        expires_at = None
        if expires_at_str is not None:
            try:
                expires_at = datetime.fromisoformat(expires_at_str.replace('Z', '+00:00'))
            except (ValueError, AttributeError):
                LOG.warning(f"Could not parse LLM expires value: {expires_at_str}")

        # Save record to local DB for audit trail
        DB_OBJ.add_llm_key(user_id=uuid, user_email=email, llm_key_id=llm_key_id,
                           llm_key_name=key_name, api_key_hash=api_key_hash,
                               created_at=created_at, expires_at=expires_at, comment=comment)

        log_event(token_hash=api_key_hash, action="create_llm_key", project_id=allowed_project,
                  user_id=uuid, user_email=email)

        return {
            'api_key': api_key,
            'llm_key_id': llm_key_id,
            'key_name': key_name,
            'created_at': created_at.strftime(OAuthCredMgr.TIME_FORMAT),
            'expires_at': expires_at.strftime(OAuthCredMgr.TIME_FORMAT) if expires_at else None,
            'comment': comment
        }

    def delete_llm_key(self, llm_key_id: str, user_email: str, cookie: str = None, token: str = None):
        """
        Delete an LLM API key
        @param llm_key_id LLM key identifier
        @param user_email User's email
        @param cookie Vouch cookie (browser auth)
        @param token FABRIC id_token (Bearer auth — alternative to cookie)
        """
        llm_api = LiteLLMApi(api_server=CONFIG_OBJ.get_llm_url(),
                                 master_key=CONFIG_OBJ.get_llm_api_key())

        # Verify the key exists and belongs to user
        try:
            key_info = llm_api.get_key_info(key_id=llm_key_id)
        except LiteLLMApiError:
            raise OAuthCredMgrError(http_error_code=NOT_FOUND,
                                    message=f"LLM key {llm_key_id} not found")

        # Check ownership: key's user_id must match, or caller must be facility operator
        key_owner = key_info.get('info', {}).get('user_id', key_info.get('user_id'))
        from fabric_cm.credmgr.external_apis.core_api import CoreApi
        core_api = CoreApi(api_server=CONFIG_OBJ.get_core_api_url(), cookie=cookie,
                           cookie_name=CONFIG_OBJ.get_vouch_cookie_name(),
                           cookie_domain=CONFIG_OBJ.get_vouch_cookie_domain_name(),
                           token=token)
        uuid, email = core_api.get_user_id_and_email()

        if key_owner != uuid:
            if not Utils.is_facility_operator(cookie=cookie):
                raise OAuthCredMgrError(f"User {user_email} is not authorized to delete this key")

        llm_api.delete_key(key_id=llm_key_id)

        # Also remove from local DB if present
        try:
            DB_OBJ.remove_llm_key(llm_key_id=llm_key_id)
        except Exception:
            LOG.warning(f"LLM key {llm_key_id} not found in local DB (may have been created externally)")

        log_event(token_hash=llm_key_id, action="delete_llm_key",
                  project_id=CONFIG_OBJ.get_llm_allowed_project(),
                  user_id=uuid, user_email=email)

    def get_llm_keys(self, cookie: str = None, token: str = None, offset: int = 0, limit: int = 200) -> list:
        """
        Get LLM keys for a user by querying LLM proxy API directly.
        Expired keys are automatically deleted before returning the list.
        @param cookie Vouch cookie
        @param token Bearer token (alternative to cookie)
        @param offset offset
        @param limit limit
        @return list of active (non-expired) LLM key records
        """
        from fabric_cm.credmgr.external_apis.core_api import CoreApi
        core_api = CoreApi(api_server=CONFIG_OBJ.get_core_api_url(), cookie=cookie,
                           cookie_name=CONFIG_OBJ.get_vouch_cookie_name(),
                           cookie_domain=CONFIG_OBJ.get_vouch_cookie_domain_name(),
                           token=token)
        uuid, email = core_api.get_user_id_and_email()

        llm_api = LiteLLMApi(api_server=CONFIG_OBJ.get_llm_url(),
                                 master_key=CONFIG_OBJ.get_llm_api_key())

        keys = llm_api.list_keys(user_id=uuid)

        # Delete expired keys automatically
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        active_keys = []
        for key in keys:
            expires_str = key.get('expires')
            if expires_str:
                try:
                    expires_dt = datetime.fromisoformat(expires_str.replace('Z', '+00:00'))
                    if expires_dt < now:
                        key_id = key.get('token')
                        if key_id:
                            try:
                                llm_api.delete_key(key_id=key_id)
                                try:
                                    DB_OBJ.remove_llm_key(llm_key_id=key_id)
                                except Exception:
                                    pass
                                LOG.info(f"Deleted expired LLM key {key_id} for user {uuid}")
                            except Exception as ex:
                                LOG.warning(f"Failed to delete expired LLM key {key_id}: {ex}")
                                active_keys.append(key)
                        continue
                except (ValueError, TypeError) as ex:
                    LOG.warning(f"Failed to parse expires field '{expires_str}': {ex}")
            active_keys.append(key)

        # Replace the UUID-namespaced alias with the user-chosen name
        for key in active_keys:
            key['key_alias'] = self._llm_key_display_name(key)

        return active_keys

    def get_llm_models(self) -> dict:
        """
        Get available LLM models and the LLM API URL.
        @return dict with 'api_host' and 'models' list
        """
        llm_api = LiteLLMApi(api_server=CONFIG_OBJ.get_llm_url(),
                                 master_key=CONFIG_OBJ.get_llm_api_key())

        models = llm_api.list_models()
        model_list = []
        for m in models:
            model_id = m.get('id', '')
            model_list.append({'modelId': model_id})

        return {
            'api_host': CONFIG_OBJ.get_llm_url(),
            'models': model_list
        }

    def validate_token(self, *, token: str) -> Tuple[str, dict]:
        """
        Validate a token
        @param token token
        @return token state and claims
        """
        claims = {}
        # Each key is pinned to its one algorithm to prevent algorithm confusion
        # attacks. The token header is only used to extract the kid for key lookup.
        try:
            kid = jwt.get_unverified_header(token).get('kid', None)
        except jwt.DecodeError as e:
            raise Exception(ValidateCode.UNPARSABLE_TOKEN)

        if kid is None:
            raise Exception(ValidateCode.UNSPECIFIED_KEY)

        signing_key = signing_keys.get(kid)
        if signing_key is None:
            raise Exception(ValidateCode.UNKNOWN_KEY)

        options = {"verify_exp": True, "verify_aud": True}

        # options https://pyjwt.readthedocs.io/en/latest/api.html
        try:
            claims = jwt.decode(token, key=signing_key.public_key, algorithms=[signing_key.alg], options=options,
                                audience=CONFIG_OBJ.get_oauth_client_id())
        except ExpiredSignatureError:
            return str(TokenState.Expired), claims
        except Exception:
            raise Exception(ValidateCode.INVALID)

        # Check if the Token is Revoked. Outside the try above, so that a token
        # CM has no record of is reported to the caller as invalid (4xx) rather
        # than turned into a bare exception and a 500.
        token_hash = self.__generate_token_hash(token=token)
        token_found_in_db = self.get_tokens(token_hash=token_hash)
        if token_found_in_db is None or len(token_found_in_db) == 0:
            raise OAuthCredMgrError(http_error_code=NOT_FOUND,
                                    message="Token is INVALID: Credential Manager has no record of it")

        state = token_found_in_db[0].get(self.STATE)
        return str(state), claims

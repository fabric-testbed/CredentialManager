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
import configparser
from datetime import datetime
from typing import List

from fabric_cm.credmgr.common.exceptions import ConfigError


class Config:
    # Sections
    SECTION_RUNTIME = 'runtime'
    SECTION_LOGGING = 'logging'
    SECTION_OAUTH = 'oauth'
    SECTION_LDAP = 'ldap'
    SECTION_JWT = 'jwt'
    SECTION_CORE_API = 'core-api'
    SECTION_VOUCH = 'vouch'
    SECTION_DATABASE = 'database'
    SECTION_LLM = 'llm'

    # Runtime parameters
    REST_PORT = 'rest-port'
    PROMETHEUS_PORT = 'prometheus-port'
    ENABLE_CORE_API = 'enable-core-api'
    ENABLE_VOUCH_COOKIE = 'enable-vouch-cookie'
    TOKEN_LIFETIME = 'token-lifetime'
    PROJECT_NAMES_IGNORE_LIST = 'project-names-ignore-list'
    ROLES_LIST = 'roles-list'
    ALLOWED_SCOPES = 'allowed-scopes'
    MAX_LLT_CNT_PER_PROJECT = 'max-llt-count-per-project'
    FACILITY_OPERATOR_ROLE = 'facility-operators-role'
    AGENT_TOKEN_MAX_LIFETIME = 'agent-token-max-lifetime'
    MAX_TOKEN_SIZE = 'max-token-size'
    LLT_ROLE_SUFFIX = 'llt-role-suffix'
    BASE_URL = 'base-url'
    CORS_ALLOWED_ORIGINS = 'cors-allowed-origins'

    # Logging Parameters
    LOGGER = 'logger'
    LOG_DIR = 'log-directory'
    LOG_FILE = 'log-file'
    METRICS_LOG_FILE = 'metrics-log-file'
    LOG_RETAIN = 'log-retain'
    LOG_SIZE = 'log-size'
    LOG_LEVEL = 'log-level'

    # Oauth Parameters
    PROVIDER = 'oauth-provider'
    TOKEN_URL = 'oauth-token-url'
    REVOKE_URL = 'oauth-revoke-url'
    JWKS_URL = 'oauth-jwks-url'
    KEY_REFRESH = 'oauth-key-refresh'
    CLIENT_ID = 'oauth-client-id'
    CLIENT_SECRET = 'oauth-client-secret'

    # LDAP Parameters
    LDAP_HOST = 'ldap-host'
    LDAP_USER = 'ldap-user'
    LDAP_PASSWORD = 'ldap-password'
    LDAP_SEARCH_BASE = 'ldap-search-base'

    # JWT Parameters
    JWT_PUBLIC_KEY = 'jwt-public-key'
    JWT_PUBLIC_KEY_KID = 'jwt-public-key-kid'
    JWT_PRIVATE_KEY = 'jwt-private-key'
    JWT_PRIVATE_KEY_PASS_PHRASE = 'jwt-pass-phrase'
    JWT_ALGORITHM = 'jwt-algorithm'
    JWT_PQ_PUBLIC_KEY = 'jwt-pq-public-key'
    JWT_PQ_PUBLIC_KEY_KID = 'jwt-pq-public-key-kid'
    JWT_PQ_PRIVATE_KEY = 'jwt-pq-private-key'
    JWT_PQ_PRIVATE_KEY_PASS_PHRASE = 'jwt-pq-pass-phrase'
    JWT_RETIRED_PUBLIC_KEYS = 'jwt-retired-public-keys'

    # Database Parameters
    DB_USER = "db-user"
    DB_PASSWORD = "db-password"
    DB_NAME = "db-name"
    DB_HOST = "db-host"

    # Project Registry Parameters
    CORE_API_URL = 'core-api-url'
    SSL_VERIFY = 'ssl_verify'

    # LLM Parameters
    LLM_URL = 'llm-url'
    LLM_API_KEY = 'llm-api-key'
    LLM_ALLOWED_PROJECT = 'llm-allowed-project'
    LLM_TEAM_ID = 'llm-team-id'
    LLM_DEFAULT_MAX_BUDGET = 'llm-default-max-budget'
    LLM_DEFAULT_DURATION = 'llm-default-duration'

    # Vouch Parameters
    VOUCH = 'vouch'
    SECRET = 'secret'
    COMPRESSION = 'compression'
    CUSTOM_CLAIMS = 'custom_claims'
    LIFETIME = 'lifetime'
    COOKIE_NAME = 'cookie-name'
    COOKIE_DOMAIN_NAME = 'cookie-domain-name'

    def __init__(self, config_parser: configparser.ConfigParser):
        self.config_parser = config_parser

    def _get_config_from_section(self, section_name: str, parameter_name: str) -> str:
        try:
            return self.config_parser.get(section_name, parameter_name)
        except Exception as e:
            raise ConfigError("Missing {} in section {} Error: {}".format(parameter_name, section_name, e))

    def get_rest_port(self) -> int:
        return int(self._get_config_from_section(self.SECTION_RUNTIME, self.REST_PORT))

    def get_prometheus_port(self) -> int:
        return int(self._get_config_from_section(self.SECTION_RUNTIME, self.PROMETHEUS_PORT))

    def is_core_api_enabled(self) -> bool:
        value = self._get_config_from_section(self.SECTION_RUNTIME, self.ENABLE_CORE_API)
        if value.lower() == 'true':
            return True
        return False

    def is_vouch_cookie_enabled(self) -> bool:
        value = self._get_config_from_section(self.SECTION_RUNTIME, self.ENABLE_VOUCH_COOKIE)
        if value.lower() == 'true':
            return True
        return False

    def get_allowed_scopes(self) -> str:
        return self._get_config_from_section(self.SECTION_RUNTIME, self.ALLOWED_SCOPES)

    def get_roles(self) -> str:
        return self._get_config_from_section(self.SECTION_RUNTIME, self.ROLES_LIST)

    def get_project_ignore_list(self) -> str:
        return self._get_config_from_section(self.SECTION_RUNTIME, self.PROJECT_NAMES_IGNORE_LIST)

    def get_token_life_time(self) -> int:
        return int(self._get_config_from_section(self.SECTION_RUNTIME, self.TOKEN_LIFETIME))

    def get_base_url(self) -> str:
        """Return the public base URL of the credential manager (e.g. https://cm.fabric-testbed.net)."""
        return self._get_config_from_section(self.SECTION_RUNTIME, self.BASE_URL).rstrip('/')

    def get_cors_allowed_origins(self) -> List[str]:
        try:
            value = self._get_config_from_section(self.SECTION_RUNTIME, self.CORS_ALLOWED_ORIGINS)
            return [o.strip() for o in value.split(',') if o.strip()]
        except ConfigError:
            return []

    def get_logger_name(self) -> str:
        return self._get_config_from_section(self.SECTION_LOGGING, self.LOGGER)

    def get_logger_dir(self) -> str:
        return self._get_config_from_section(self.SECTION_LOGGING, self.LOG_DIR)

    def get_logger_file(self) -> str:
        return self._get_config_from_section(self.SECTION_LOGGING, self.LOG_FILE)

    def get_metrics_log_file(self) -> str:
        return self._get_config_from_section(self.SECTION_LOGGING, self.METRICS_LOG_FILE)

    def get_logger_level(self) -> str:
        return self._get_config_from_section(self.SECTION_LOGGING, self.LOG_LEVEL)

    def get_logger_retain(self) -> int:
        return int(self._get_config_from_section(self.SECTION_LOGGING, self.LOG_RETAIN))

    def get_logger_size(self) -> int:
        return int(self._get_config_from_section(self.SECTION_LOGGING, self.LOG_SIZE))

    def get_jwt_public_key(self) -> str:
        return self._get_config_from_section(self.SECTION_JWT, self.JWT_PUBLIC_KEY)

    def get_jwt_public_key_kid(self):
        """Key id of the RSA signing key. Optional; None means the key's RFC 7638 thumbprint."""
        return self._get_optional_jwt_config(self.JWT_PUBLIC_KEY_KID)

    def get_jwt_private_key(self) -> str:
        return self._get_config_from_section(self.SECTION_JWT, self.JWT_PRIVATE_KEY)

    def get_jwt_private_key_pass_phrase(self) -> str:
        return self._get_config_from_section(self.SECTION_JWT, self.JWT_PRIVATE_KEY_PASS_PHRASE)

    def _get_optional_jwt_config(self, parameter_name: str):
        """A [jwt] setting that may be absent or left blank; None in either case."""
        value = self.config_parser.get(self.SECTION_JWT, parameter_name, fallback=None)
        return value.strip() or None if value else None

    def get_jwt_algorithm(self) -> str:
        return self._get_optional_jwt_config(self.JWT_ALGORITHM) or 'RS256'

    def get_jwt_pq_public_key(self):
        return self._get_optional_jwt_config(self.JWT_PQ_PUBLIC_KEY)

    def get_jwt_pq_public_key_kid(self):
        return self._get_optional_jwt_config(self.JWT_PQ_PUBLIC_KEY_KID)

    def get_jwt_pq_private_key(self):
        return self._get_optional_jwt_config(self.JWT_PQ_PRIVATE_KEY)

    def get_jwt_pq_private_key_pass_phrase(self):
        return self._get_optional_jwt_config(self.JWT_PQ_PRIVATE_KEY_PASS_PHRASE)

    def get_jwt_retired_public_keys(self):
        """Public keys that no longer sign but are still published, as kid=path entries."""
        return self._get_optional_jwt_config(self.JWT_RETIRED_PUBLIC_KEYS)

    def get_oauth_provider(self) -> str:
        return self._get_config_from_section(self.SECTION_OAUTH, self.PROVIDER)

    def get_oauth_token_url(self) -> str:
        return self._get_config_from_section(self.SECTION_OAUTH, self.TOKEN_URL)

    def get_oauth_jwks_url(self) -> str:
        return self._get_config_from_section(self.SECTION_OAUTH, self.JWKS_URL)

    def get_oauth_revoke_url(self) -> str:
        return self._get_config_from_section(self.SECTION_OAUTH, self.REVOKE_URL)

    def get_oauth_client_id(self) -> str:
        return self._get_config_from_section(self.SECTION_OAUTH, self.CLIENT_ID)

    def get_oauth_client_secret(self) -> str:
        return self._get_config_from_section(self.SECTION_OAUTH, self.CLIENT_SECRET)

    def get_oauth_key_refresh(self) -> datetime:
        value = self._get_config_from_section(self.SECTION_OAUTH, self.KEY_REFRESH)
        return datetime.strptime(value, "%H:%M:%S")

    def get_ldap_host(self):
        return self._get_config_from_section(self.SECTION_LDAP, self.LDAP_HOST)

    def get_ldap_user(self):
        return self._get_config_from_section(self.SECTION_LDAP, self.LDAP_USER)

    def get_ldap_pwd(self):
        return self._get_config_from_section(self.SECTION_LDAP, self.LDAP_PASSWORD)

    def get_ldap_search_base(self):
        return self._get_config_from_section(self.SECTION_LDAP, self.LDAP_SEARCH_BASE)

    def is_core_api_ssl_verify(self) -> bool:
        value = self._get_config_from_section(self.SECTION_CORE_API, self.SSL_VERIFY)
        if value.lower() == 'true':
            return True
        return False

    def get_core_api_url(self) -> str:
        return self._get_config_from_section(self.SECTION_CORE_API, self.CORE_API_URL)

    def get_vouch_secret(self) -> str:
        return self._get_config_from_section(self.SECTION_VOUCH, self.SECRET)

    def is_vouch_cookie_compressed(self) -> bool:
        value = self._get_config_from_section(self.SECTION_VOUCH, self.COMPRESSION)
        if value.lower() == 'true':
            return True
        return False

    def get_vouch_custom_claims(self) -> List[str]:
        value = self._get_config_from_section(self.SECTION_VOUCH, self.CUSTOM_CLAIMS)
        return value.split(',')

    def get_vouch_cookie_lifetime(self) -> int:
        return int(self._get_config_from_section(self.SECTION_VOUCH, self.LIFETIME))

    def get_vouch_cookie_name(self) -> str:
        return self._get_config_from_section(self.SECTION_VOUCH, self.COOKIE_NAME)

    def get_vouch_cookie_domain_name(self) -> str:
        return self._get_config_from_section(self.SECTION_VOUCH, self.COOKIE_DOMAIN_NAME)

    def get_providers(self) -> dict:
        """
        Constructor providers dict based on the information provided in config file
        """
        providers = {}
        provider = self.get_oauth_provider()
        providers[provider] = {}
        providers[provider]['client_id'] = self.get_oauth_client_id()
        providers[provider]['client_secret'] = self.get_oauth_client_secret()
        providers[provider]['token_uri'] = self.get_oauth_token_url()
        providers[provider]['revoke_uri'] = self.get_oauth_revoke_url()

        return providers

    def get_database_name(self) -> str:
        return self._get_config_from_section(section_name=self.SECTION_DATABASE, parameter_name=self.DB_NAME)

    def get_database_user(self) -> str:
        return self._get_config_from_section(section_name=self.SECTION_DATABASE, parameter_name=self.DB_USER)

    def get_database_password(self) -> str:
        return self._get_config_from_section(section_name=self.SECTION_DATABASE, parameter_name=self.DB_PASSWORD)

    def get_database_host(self) -> str:
        return self._get_config_from_section(section_name=self.SECTION_DATABASE, parameter_name=self.DB_HOST)

    def get_max_llt_per_project(self) -> int:
        return int(self._get_config_from_section(self.SECTION_RUNTIME, self.MAX_LLT_CNT_PER_PROJECT))

    def get_agent_token_max_lifetime(self) -> int:
        """Longest an agent token may live, in hours. Optional; defaults to two weeks,
        the longest FABRIC slice lease. An agent token never outlives its parent either."""
        value = self.config_parser.get(self.SECTION_RUNTIME, self.AGENT_TOKEN_MAX_LIFETIME, fallback=None)
        return int(value) if value and value.strip() else 336

    def get_max_token_size(self) -> int:
        """Longest token that may be issued, in characters of the compact JWS. Optional;
        the default leaves room for "Authorization: Bearer " inside a 32k header buffer."""
        value = self.config_parser.get(self.SECTION_RUNTIME, self.MAX_TOKEN_SIZE, fallback=None)
        return int(value) if value and value.strip() else 30000

    def get_facility_operator_role(self) -> str:
        return self._get_config_from_section(self.SECTION_RUNTIME, self.FACILITY_OPERATOR_ROLE)

    def get_llt_role_suffix(self) -> str:
        return self._get_config_from_section(self.SECTION_RUNTIME, self.LLT_ROLE_SUFFIX)

    def get_llm_url(self) -> str:
        return self._get_config_from_section(self.SECTION_LLM, self.LLM_URL)

    def get_llm_api_key(self) -> str:
        return self._get_config_from_section(self.SECTION_LLM, self.LLM_API_KEY)

    def get_llm_allowed_project(self) -> str:
        return self._get_config_from_section(self.SECTION_LLM, self.LLM_ALLOWED_PROJECT)

    def get_llm_team_id(self) -> str:
        return self._get_config_from_section(self.SECTION_LLM, self.LLM_TEAM_ID)

    def get_llm_default_max_budget(self) -> float:
        return float(self._get_config_from_section(self.SECTION_LLM, self.LLM_DEFAULT_MAX_BUDGET))

    def get_llm_default_duration(self) -> str:
        return self._get_config_from_section(self.SECTION_LLM, self.LLM_DEFAULT_DURATION)

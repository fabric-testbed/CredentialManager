from datetime import timedelta

from fss_utils.jwt_validate import JWTValidator
import prometheus_client

from fabric_cm.credmgr.config import CONFIG_OBJ
from fabric_cm.credmgr.logging import LOG
from fabric_cm.credmgr.token.signing_keys import load_signing_keys

received_counter = prometheus_client.Counter('Requests_Received', 'HTTP Requests', ['method', 'endpoint'])
success_counter = prometheus_client.Counter('Requests_Success', 'HTTP Success', ['method', 'endpoint'])
failure_counter = prometheus_client.Counter('Requests_Failed', 'HTTP Failures', ['method', 'endpoint'])

# initialize CI Logon Token Validation
CILOGON_CERTS = CONFIG_OBJ.get_oauth_jwks_url()
CILOGON_KEY_REFRESH = CONFIG_OBJ.get_oauth_key_refresh()
LOG.info(f'Initializing JWT Validator to use {CILOGON_CERTS} endpoint, '
         f'refreshing keys every {CILOGON_KEY_REFRESH} HH:MM:SS')
jwt_validator = JWTValidator(url=CILOGON_CERTS,
                             refresh_period=timedelta(hours=CILOGON_KEY_REFRESH.hour,
                                                      minutes=CILOGON_KEY_REFRESH.minute,
                                                      seconds=CILOGON_KEY_REFRESH.second),
                             audience=CONFIG_OBJ.get_oauth_client_id())

# The keys Fabric tokens are signed with: always RSA, and an ML-DSA key once
# one is configured. See fabric_cm.credmgr.token.signing_keys for the rollout.
try:
    signing_keys = load_signing_keys(CONFIG_OBJ, logger=LOG)
except Exception as e:
    LOG.error(f"Failed to load the token signing keys: {e}")
    raise

fabric_jwks = signing_keys.jwks()
LOG.info(f"Signing Fabric tokens with {signing_keys.active.alg} (kid {signing_keys.active.kid}); "
         f"publishing {len(fabric_jwks['keys'])} key(s)")

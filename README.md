[![PyPI](https://img.shields.io/pypi/v/fabric-credmgr?style=plastic)](https://pypi.org/project/fabric-credmgr/)

# CredentialManager

 ## Table of Contents

 - [Overview](#overview)
 - [Requirements](#requirements)
 - [Architecture](#architecture)
 - [API Specification](#apispec)
   - [Version](#apiversion)
   - [Certs](#apicerts)
   - [Token Management](#apitokens)
   - [CLI Token Flow](#apicli)
   - [LLM Token Management](#apillm)
 - [Frontend (cm-app)](#frontend)
   - [FABRIC Tokens Page](#pagetokens)
   - [Storage Page](#pagestorage)
   - [LLM Tokens Page](#pagellm)
 - [Swagger Server](#swagger)
   - [Generate a new Server Stub](#generate)
 - [Usage](#usage)
   - [Configuration](#config)
   - [Deployment](#deploy)
   - [Validate Token Issued By Credential Manager](#validate)
   - [Rotating the signing key](#rotation)
   - [Dependencies](#dependencies)
   - [Post-quantum keys](#pqkeys)
 - [Logging](#logging)
   - [Filebeat Configuration](#filebeat)
   - [Logstash Filters](#logstash)
 - [Metrics](#metrics)
   - [Sample Output](#samples)
 - [API Examples](#examples)

## <a name="overview"></a>Overview
Fabric uses CILogon 2.0 and COmanage for Identity Authentication and Authorization management.
Fabric Credential Manager provides generation and refresh of credentials for Fabric users.
This package includes:
 - REST API server (Connexion/Flask) supporting token create/refresh/revoke operations
 - LLM token management via LiteLLM proxy integration for FABRIC AI services
 - CLI token flow for headless/remote token creation with browser-based authentication
 - React/Next.js frontend for managing tokens via a web interface
 - A Storage page front-ending the FABRIC **Ceph Manager** service (CephFS subvolumes and S3
   buckets, keys and quotas) — the only page that calls a service other than Credmgr
 - Uses Vouch-Proxy (with Nginx) to enable authentication using CILogon

Credential Manager can resolve roles directly from CoManage via LDAP queries or via the project registry. This is a configurable option.

 ![Component Diagram](./images/credmgr.png)

## <a name="requirements"></a>Requirements
- Python 3.11+
- `cryptography` 48 or later (installed as a dependency; needed for the optional ML-DSA token signing)
- Node.js 20+ (for the frontend — Next.js 16; the cm-app Docker build uses `node:22`)

## <a name="architecture"></a>Architecture

### Backend (`fabric_cm/`)

- **`credmgr/swagger_server/`** — Connexion-based API server. OpenAPI 3.0.3 spec in `swagger/swagger.yaml` defines all endpoints. Controllers in `controllers/` handle routing; response logic lives in `response/`.
- **`credmgr/core/oauth_credmgr.py`** — Central business logic: OAuth2 token create/refresh/revoke, JWT generation, LDAP role resolution, CILogon integration, LLM key management.
- **`credmgr/config/config.py`** — ConfigParser-based config loaded from `/etc/credmgr/config`. Sections: runtime, oauth, ldap, jwt, core-api, vouch, database, llm.
- **`credmgr/external_apis/`** — LDAP role lookup (`ldap.py`), Core API project queries (`core_api.py`), and LiteLLM proxy integration (`litellm_api.py`).
- **`credmgr/token/token_encoder.py`** — JWT encoding/decoding, signed with the active signing key.
- **`credmgr/token/signing_keys.py`**, **`credmgr/token/mldsa.py`** — the token signing keys (RSA, and optionally post-quantum ML-DSA); see [Post-quantum keys](#pqkeys).
- **`db/db_api.py`** — SQLAlchemy ORM with PostgreSQL for token records.

### Frontend (`cm-app/`)

Next.js application with TypeScript, Tailwind CSS, and shadcn/ui components. See [Frontend](#frontend) section for details.

### Authentication Flow

Requests → Nginx (SSL termination) → Vouch-Proxy (OIDC with CILogon) → Credmgr API. Vouch sets a JWT cookie with user claims; Credmgr extracts these to generate FABRIC tokens.

### Docker Services

docker-compose.yml orchestrates: PostgreSQL, Nginx (reverse proxy), Credmgr API, cm-app (frontend), Vouch-Proxy.

## <a name="apispec"></a>API Specification

### <a name="apiversion"></a>Version

Resource | Action | Input | Output
:--------|:----:|:---:|:---:
`GET /version` | Get current API version | — | Version JSON

### <a name="apicerts"></a>Certs

Resource | Action | Input | Output
:--------|:----:|:---:|:---:
`GET /certs` | Get public JWKS keys for token signature verification | — | JWKS JSON

The first key is always the RSA key (`kty: RSA`, `alg: RS256`). When a post-quantum key is configured it is listed
after it as `kty: AKP`, `alg: ML-DSA-65`, with the key in `pub`; see [Post-quantum keys](#pqkeys). Verifiers should
select the key by the token's `kid` and skip key types they do not support.

### <a name="apitokens"></a>Token Management

Resource | Action | Parameters | Output
:--------|:----:|:---:|:---:
`POST /tokens/create` | Create tokens | `project_id`, `project_name`, `scope` (default: all), `lifetime` (hours, max 1512, default 4), `comment` (10-100 chars) | Token JSON
`POST /tokens/refresh` | Refresh tokens | `project_id`, `project_name`, `scope`; body: refresh token | Token JSON
`POST /tokens/revoke` | Revoke a token | body: token object | —
`POST /tokens/revokes` | Revoke a token (alternate) | body: token object | —
`POST /tokens/validate` | Validate an identity token | body: token object | Decoded token
`GET /tokens` | List tokens for a user | `token_hash`, `project_id`, `expires`, `states` (Nascent/Valid/Refreshed/Revoked/Expired), `limit` (1-200), `offset` | Token list
`GET /tokens/revoke_list` | List revoked tokens as `sha256(token)` hex | `project_id` | Hash list
`DELETE /tokens` | Delete all user tokens; revoked tokens are kept until they expire | — | Deleted and kept counts
`DELETE /tokens/{token_hash}` | Delete specific token; 409 if it is revoked and not yet expired | path: `token_hash` | —

`token_hash` is CM's own identifier for a token, used by `GET /tokens`, revoke and delete. The revoke list carries a
different value: the SHA-256 hex digest of the token string exactly as issued (`hashlib.sha256(token.encode()).hexdigest()`),
which is what a service checking a bearer token can compute.

### <a name="apicli"></a>CLI Token Flow

Resource | Action | Parameters | Output
:--------|:----:|:---:|:---:
`GET /tokens/create_cli` | Create token via CLI browser flow | `project_id`, `project_name`, `scope`, `lifetime`, `comment`, `redirect_uri` (required, must be `http://localhost:PORT/...`) | 302 redirect or HTML delivery page

The CLI flow is a two-phase process:
1. **Phase 1** (not authenticated): Saves parameters in a cookie, redirects to Vouch/CILogon login. The redirect URL is built from the trusted `base-url` config value.
2. **Phase 2** (authenticated): Creates the token, serves an HTML page that attempts a JS fetch to the localhost `redirect_uri`. If the CLI is unreachable (remote VM), shows a copyable authorization code for manual paste.

### <a name="apillm"></a>LLM Token Management

Resource | Action | Parameters | Output
:--------|:----:|:---:|:---:
`POST /tokens/create_llm` | Create an LLM API key | `key_name` (max 100), `comment` (max 100), `duration` (days, 1-30, default 30), `models` (comma-separated model IDs) | Key JSON
`GET /tokens/llm_keys` | List LLM keys for a user | `limit` (1-200), `offset` | Key list
`GET /tokens/llm_models` | List available LLM models | — | Model list
`DELETE /tokens/delete_llm/{llm_key_id}` | Delete an LLM key | path: `llm_key_id` | —

LLM tokens are managed via LiteLLM proxy. Users must be members of the configured LLM project (default: `FABRIC-LLM`). The optional `models` parameter restricts the key to specific models; if omitted, the key has access to all available models.

## <a name="frontend"></a>Frontend (cm-app)

The frontend is a Next.js application located in `cm-app/`.

### <a name="pagetokens"></a>FABRIC Tokens Page (`/`)
- Create tokens with project selection (only active projects shown), configurable lifetime, scope, and comment
- Token holders get extended lifetime limits (up to 9 weeks); non-holders limited to 4 hours
- List all tokens with state badges, click-to-copy token hashes
- Revoke tokens with confirmation dialog
- Copy or download created tokens
- Collapsible "Advanced" section for token validation

### <a name="pagestorage"></a>Storage Page (`/storage`)

Manages FABRIC's distributed Ceph storage. Unlike the other pages this one does
not talk to Credmgr: it calls the **Ceph Manager** service
through the `/api/storage` proxy route, authenticating with the user's FABRIC token.

The Ceph Manager URL is runtime configuration: set `STORAGE_API_URL` in the
`cm-app` container's environment (see the commented example in
`docker-compose.yml`), e.g. `STORAGE_API_URL=https://ceph-mgr.fabric-testbed.net`.
**There is no default.** Production must set it explicitly; when it is unset or
empty the proxy answers `503 {"detail": "Storage is not enabled in this
environment"}` and makes no outbound request, so a deployment without Ceph
(alpha, beta) never forwards user tokens to another tier's Ceph Manager.
The variable is read at run time, not build time: changing it needs a container
restart but no rebuild.

`GET /api/storage-status` reports `{"enabled", "serviceProjectUuid"}` to the UI
(never the upstream URL). `enabled` is true iff `STORAGE_API_URL` is set; the
Storage and Storage Admin links appear only then, and the pages show a "Storage
is not enabled in this environment" notice otherwise, without minting a token
or calling `/api/storage`. `serviceProjectUuid` comes from the optional
`STORAGE_SERVICE_PROJECT_UUID` (default: the production `Service - FABRIC Ceph`
project, `6b8dd6eb-4b2b-4656-b3ee-ce61f91a12b4`), since alpha and beta have
their own Core API databases. Both variables are read at run time; changing either needs a
container restart, not a rebuild.

A cluster picker selects the region; each region is an independent Ceph
deployment, so the same identity in two regions is two separate accounts.

- **POSIX Volumes** tab — CephFS subvolumes and their CephX keyrings, with the
  mount details needed to use them.
- **S3 Buckets** tab — the user's buckets with owner, objects, bytes used, the
  configured quota, and versioning state, plus **Get S3 Credentials** which
  fetches or mints an access keypair and renders a ready-to-paste `~/.s3cfg`.
  Object data goes straight from the client to the RGW gateway; it never passes
  through this portal.

Operators — FABRIC facility administrators and **owners** of the
`Service - FABRIC Ceph` project — additionally get every bucket on the cluster,
Create / Delete / Quota actions, and a panel to provision S3 accounts for
project members. The distinction is computed by `isStorageProjectOwnerRole()`,
which accepts only the `<service-project-uuid>-po` role, matching the Ceph Manager's own check.
The UI only hides what the server would refuse anyway — the API is the control,
not the button.

Enabled per deployment by `STORAGE_API_URL` (see above).

### <a name="pagellm"></a>LLM Tokens Page (`/llm`)
- Create LLM API keys with model selection (multi-select with "Select All"), duration, and optional name/comment
- Auto-generated configurations in tabbed view:
  - **API Key** tab — raw key for direct use
  - **Chatbox Config** tab — ready-to-use JSON config (copy or download)
  - **Claude Code Config** tab — `fabric-settings.json` (copy or download)
- List all LLM keys with spend tracking, budget limits, and expiration
- Delete keys with confirmation dialog
- Controlled by `featureFlags.llmTokens`

### Feature flags

`cm-app/src/lib/config.ts` carries the flags that gate the optional pages:

| Flag | Default in git | Page |
|---|---|---|
| `llmTokens` | `false` | `/llm` |

Deployments override these in their own checkout, so what is enabled in
production will not necessarily match the defaults above.

### Navigation
- **FABRIC Tokens** link — always visible when logged in
- **LLM Tokens** link — visible only when `featureFlags.llmTokens` is enabled
- **Storage** link — visible only when `/api/storage-status` reports Storage enabled (`STORAGE_API_URL` set)

### Build Commands
```bash
cd cm-app
npm install        # install dependencies
npm run dev        # development server
npm run build      # production build
npm test           # run tests
```

## <a name="swagger"></a>Swagger Server
The swagger server was generated by the [swagger-codegen](https://github.com/swagger-api/swagger-codegen) project. By using the
[OpenAPI-Spec](https://github.com/swagger-api/swagger-core/wiki) from a remote server, you can easily generate a server stub.

Credmgr uses the [Connexion](https://github.com/zalando/connexion) library on top of Flask.


### <a name="generate"></a>Generate a new server stub
In a browser, go to [Swagger definition](https://app.swaggerhub.com/apis/kthare10/credmgr/1.0.2)

From the generate code icon (downward facing arrow), select Download API > JSON Resolved

A file named kthare10-credmgr-1.0.2-resolved.json should be downloaded. Rename it as openapi.json and copy it to CredentialManager/fabric/credmgr. Run the following command to generate the Flask based server.

```bash
$ cd fabric/credmgr/
$ cp kthare10-credmgr-1.0.2-resolved.json openapi.json
$ ./update_swagger_stub.sh
```

Remove existing swagger_server directory and move my_server/swagger_server to swagger_server after verifying all changes are as expected.

## <a name="usage"></a>Usage

### <a name="config"></a>Configuration

#### Nginx Config
No change is needed for development deployment, for production, enable password if Certs have one.
```
 server {
     listen 443 ssl http2;
     server_name $host;

     #ssl_password_file /etc/keys/fifo;
     ssl_certificate /etc/ssl/public.pem;
     ssl_certificate_key /etc/ssl/private.pem;
```
The config prefers the hybrid post-quantum TLS key exchange (`ssl_ecdh_curve X25519MLKEM768:...`); see [Post-quantum keys](#pqkeys).

#### CILogon Client Registration
- To get started, register your client at https://cilogon.org/oauth2/register and wait for notice of approval. Please register your callback URLs on that page with care. They are the only callback URLs that may be used by your client unless you later contact help@cilogon.org and request a change to your registration.
- Upon completion the user will be issued a `CILOGON_CLIENT_ID` and `CILOGON_CLIENT_SECRET`.
NOTE: Callback url should match the url specified in Vouch Proxy Config

#### Vouch Config
Copy the `vouch/config_template` as `vouch/config`
Adjust the settings to suit your deployment environment
- `jwt.secret:` - must be changed - if using in production, it likely needs to be the same as on all other services, e.g. Project Registry
- `cookie.domain:` - your domain (default `127.0.0.1`)
- `cookie.name:` - your cookie name (default `fabric-service`)
- `oauth.client_id:` - CILogon Client ID (default `CILOGON_CLIENT_ID`)
- `oauth.client_secret:` - CILogon Client Secret (default `CILOGON_CLIENT_SECRET`)
- `oauth.callback_url:` - OIDC callback URL (default `https://127.0.0.1:8443/auth`)

#### Credmgr Config
Copy `config_template` file as `config`.
Adjust the settings to suit your deployment environment.

```
[runtime]
rest-port = 7000
prometheus-port = 8100
enable-core-api = True
enable-vouch-cookie = True
token-lifetime = 3600
# Optional. Longest token that may be issued, in characters (default 30000); see "Token size" below
max-token-size = 30000
# Public base URL of this credential manager instance (used for safe redirects in CLI token flow)
base-url = https://cm.fabric-testbed.net

[oauth]
oauth-client-id =
oauth-client-secret =

[jwt]
# RSA key pair Fabric tokens are signed with (2048 bits or more), and the key id published in /certs.
# Leave the kid blank to use the key's RFC 7638 thumbprint; a deployment already issuing tokens
# keeps the kid it publishes today.
jwt-public-key = /etc/credmgr/public.pem
jwt-public-key-kid =
jwt-private-key = /etc/credmgr/private.pem
jwt-pass-phrase =
# RS256 (default) or ML-DSA-44 / ML-DSA-65 / ML-DSA-87
jwt-algorithm = RS256
# Optional post-quantum key; leave blank to disable. See "Post-quantum keys" before setting these.
jwt-pq-public-key =
jwt-pq-public-key-kid =
jwt-pq-private-key =
jwt-pq-pass-phrase =
# Optional. Public keys rotated out of signing, as kid=path entries; see "Rotating the signing key"
jwt-retired-public-keys =

[vouch]
secret =
cookie-name = fabric-service
cookie-domain-name = cookie_domain

[core-api]
core-api-url = https://core-api.fabric-testbed.net/

[database]
db-user = fabric
db-password = fabric
db-name = credmgr
db-host = credmgr-db:5432

[llm]
llm-url = https://ai.fabric-testbed.net
llm-api-key = <MASTER_KEY>
llm-allowed-project = FABRIC-LLM
llm-team-id = <LLM_TEAM_ID>
llm-default-max-budget = 10.0
llm-default-duration = 30d
```

Environment-specific `base-url` values:
- **alpha**: `https://alpha-2.fabric-testbed.net`
- **beta**: `https://beta-2.fabric-testbed.net`
- **production**: `https://cm.fabric-testbed.net`

##### Token size

A token travels in an `Authorization: Bearer ...` header, and every proxy limits the length of a header line
(`large_client_header_buffers 4 32k` in `nginx/nginx.conf`). Two kinds of token grow with the request: an all-project
token (`project_id=all`) lists every active project the user belongs to, and an agent token names up to 100 slices on
top of its parent's claims. An all-project token passes 32k at roughly 150 to 200 projects, sooner when signed with
ML-DSA.

`max-token-size` is the longest token Credential Manager will issue, counted in characters of the signed token.
A request for a longer one is refused with `400` and a message saying what to do (ask for a single project; name
fewer slices), on `/tokens/create`, `/tokens/create_cli`, `/tokens/refresh` and `/tokens/create_agent`. Nothing is
recorded for a refused token, and a refused refresh still returns the new refresh token. The default, 30000, fits a
32k buffer with the `Authorization: Bearer ` prefix; lower it if any service accepting Fabric tokens sits behind a
proxy with a smaller buffer.

### <a name="deploy"></a>Deployment

Once the config file has been updated, bring up the containers. By default, self-signed certificates kept in ssl directory are used and referred in docker-compose.yml.
For production, signed certificates must be used.

Tokens are signed with their own key pair, not the TLS key. Generate it once into `./jwt` (mounted by docker-compose.yml)
and copy the `[jwt]` settings the script prints into `config`:

```bash
python scripts/generate_jwt_keys.py
```

An existing deployment that keeps its current RSA signing key should place that pair at `./jwt/private.pem` and
`./jwt/public.pem` instead, and keep the `jwt-public-key-kid` it already publishes: tokens name the kid in their
header, so changing it makes every outstanding token unverifiable. To replace the key, see
[Rotating the signing key](#rotation).

Startup checks the RSA key the way it checks the ML-DSA key, and fails with an explanation rather than issue tokens
nobody can verify:

- The RSA signing key must be at least 2048 bits. Verifiers refuse shorter keys, and so does
  `scripts/generate_jwt_keys.py --rsa-bits`.
- `jwt-private-key` and `jwt-public-key` must be a pair (and `jwt-pass-phrase` must open the private key).
- `jwt-public-key-kid` is optional. Left blank, the kid is the key's RFC 7638 thumbprint, which is also what
  `scripts/generate_jwt_keys.py` prints. A configured value is used unchanged. `config_template` used to ship a
  concrete kid (`b4151672...`); a deployment still using it starts, with a warning in the log, because it publishes
  a kid that is not derived from its key and may be shared with other deployments. Leave it while tokens issued
  under it are outstanding, and give the next key its own kid when you rotate.

Every token carries `sub`. A request whose identity token has no subject is refused with `400`, and an agent token
cannot be minted from a parent without one.

```bash
# bring up via docker-compose
docker-compose up -d
```

#### Upgrade notes

**`Tokens.token_sha256` column.** The revoke list is built from a `token_sha256` column on the `Tokens` table. On
every start CM runs, in one transaction under a Postgres advisory lock:

```sql
ALTER TABLE "Tokens" ADD COLUMN IF NOT EXISTS token_sha256 VARCHAR;
CREATE INDEX IF NOT EXISTS "ix_Tokens_token_sha256" ON "Tokens" (token_sha256);
```

No manual step and no config change are needed; the statements do nothing once applied. The database user needs to
own the `Tokens` table (it does if CM created it). Tokens issued before the upgrade have no value in the column, as
CM never stores the token itself, so they are not in the revoke list; CM's own `/tokens/validate` still reports
them as revoked. They age out within the maximum token lifetime (1512 hours).

### <a name="validate"></a>Validate Token issued by Credential Manager

FABRIC applications using Fabric Tokens issued by Credential Manager can validate the token against the Credential Manager Json Web Keys.
Below is a snippet of example python code for validating the tokens:
```python
from datetime import datetime, timedelta

from fss_utils.jwt_validate import JWTValidator, ValidateCode

# Credential Manager JWKS Url
CREDMGR_CERTS = "https://cm.fabric-testbed.net/certs"

# Uses HH:MM:SS (less than 24 hours)
CREDMGR_KEY_REFRESH = "00:10:00"
t = datetime.strptime(CREDMGR_KEY_REFRESH, "%H:%M:%S")
jwt_validator = JWTValidator(url=CREDMGR_CERTS,
                             refresh_period=timedelta(hours=t.hour, minutes=t.minute, seconds=t.second))

# Assumption that encoded_token variable contains the Fabric Token
code, claims_or_exception = jwt_validator.validate_jwt(token=encoded_token, verify_exp=True)
if code is not ValidateCode.VALID:
    # The second value is the exception, or None for some codes (for example UNKNOWN_KEY)
    raise Exception(f"Unable to validate provided token: {code.interpret(claims_or_exception)}")

# On success the second value is the verified claims
decoded_token = claims_or_exception
```

`verify_exp` is off by default in `JWTValidator`; pass `verify_exp=True` to reject expired tokens. The validator
verifies the signature only: whether a token has been revoked is known to Credential Manager alone
(`POST /tokens/validate`).

Any `fss_utils` release verifies RS256 tokens. Verifying tokens signed with ML-DSA needs `fss_utils` 1.8.0 or later
and `cryptography` 48 or later; see [Post-quantum keys](#pqkeys) for when that matters.

### <a name="rotation"></a>Rotating the signing key

Replacing a signing key without invalidating the tokens it signed takes an overlap: the old public key stays in
`/certs`, under the kid it always had, until the last token it signed has expired. Verifiers cache the key set and
re-read it when they meet a kid they do not know, so the new key needs a kid of its own.

1. Generate the new pair (`python scripts/generate_jwt_keys.py --out jwt-new`), and note the kid the old key is
   published under today (`curl https://<cm>/certs`).
2. Mount the old **public** key next to the new pair (see the commented line in docker-compose.yml). Its private key
   is no longer needed by Credential Manager; remove it from the host.
3. In `[jwt]`, point `jwt-public-key` / `jwt-private-key` at the new pair, set `jwt-public-key-kid` to a **new**
   value (or leave it blank for the thumbprint), and list the old key as retired under its **old** kid:

   ```
   jwt-retired-public-keys = <old kid>=/etc/credmgr/retired-public.pem
   ```

   Several entries are separated by commas. An entry that is only a path uses the key's RFC 7638 thumbprint as its
   kid, which is right only if that is the kid it was published under.
4. Restart `credmgr`. `/certs` lists the signing RSA key first, then the ML-DSA key if one is configured, then the
   retired keys. New tokens are signed with the new key; tokens signed with the old one keep validating, here and
   at every service that verifies against `/certs`.
5. Remove the retired entry once the longest token the old key could have signed has expired: 1512 hours (nine
   weeks) after step 4.

A retired key is never used to sign and needs no private key. Startup fails if two published keys share a kid, or a
retired key cannot be read or is neither RSA nor ML-DSA. An ML-DSA key is rotated the same way, with `jwt-pq-*`
pointing at the new pair. Services that take the first key in `/certs` instead of selecting by kid (see below) verify
only against the new RSA key from step 4 on; for them the rotation still invalidates outstanding tokens.

### <a name="dependencies"></a>Dependencies

`pyproject.toml` declares every package the code imports directly. `uv.lock` fixes the exact version of each of
them and of everything they pull in, and the image is built from it: the Dockerfile installs the locked set with
hash checking and pins its base images, so two builds of the same commit contain the same libraries. This matters
most for PyJWT, `cryptography`, `fabric_fss_utils` and `joserfc`, which decide how tokens are encoded and what
`/certs` publishes.

Versions move through pull requests, not rebuilds. Dependabot (`.github/dependabot.yml`) opens them weekly for
`uv.lock` and for the base images, with the token libraries in a pull request of their own. To refresh by hand
(needs [uv](https://docs.astral.sh/uv/)):

```bash
uv lock                               # after editing dependencies in pyproject.toml
uv lock --upgrade-package pyjwt       # move one package
uv lock --upgrade                     # move everything
uv sync --frozen --extra test && uv run --frozen pytest tests   # run the suite against the locked set
```

Commit `uv.lock` with the change. The image build fails if `uv.lock` is missing.

### <a name="pqkeys"></a>Post-quantum keys

Two public-key mechanisms protect this service, and both can be broken by a large quantum computer: the TLS key
exchange and the RSA signature on Fabric tokens. (The Vouch cookie signature and the stored token hashes are symmetric,
HMAC-SHA256, and are not affected in the same way.)

**TLS.** `nginx/default.conf` prefers the hybrid `X25519MLKEM768` key exchange, so sessions recorded today cannot be
decrypted later. Clients that do not offer it negotiate a classical group as before. It needs nginx built against
OpenSSL 3.5 or later, which the image in docker-compose.yml is. The TLS certificate itself is still RSA/ECDSA: public
CAs do not issue post-quantum certificates yet.

**Token signatures.** Credential Manager can sign tokens with ML-DSA (FIPS 204) instead of RS256. The JOSE encoding
follows draft-ietf-cose-dilithium: `alg` is `ML-DSA-65` and the public key is published as a JWK of type `AKP`.
Every service that validates Fabric tokens has to understand that before it is switched on, so the rollout is three
separate steps, each a config change and a restart of `credmgr`:

1. **Upgrade the validators.** Every service validating Fabric tokens through `fss_utils` needs release 1.8.0 or
   later, whose `JWTValidator` loads `AKP` keys and skips keys it cannot use, together with `cryptography >= 48`.
   Older releases parse every key in `/certs` as RSA and reject *all* tokens, RS256 ones included, once a second kind
   of key appears there. Nothing changes in Credential Manager in this step.

   Not every service verifies through `fss_utils`. Core API, Artifact Manager and Publication Tracker verify with
   PyJWT directly and accept RS256 only; Core API and the released Artifact Manager also take the *first* key listed
   in `/certs` instead of selecting by `kid`. A new `fss_utils` does not cover them, so each has to be confirmed by
   its owner separately, before step 2 and again before step 3
   ([system-service-utils#44](https://github.com/fabric-testbed/system-service-utils/issues/44)). There may be
   other such verifiers; check before publishing.
2. **Publish the key.** Generate a pair with `python scripts/generate_jwt_keys.py --pq-only`, mount it (see the
   commented lines in docker-compose.yml) and set `jwt-pq-public-key`, `jwt-pq-private-key` and
   `jwt-pq-public-key-kid`. `/certs` now lists both keys, the RSA key always first so that a verifier taking the
   first key keeps working. Tokens are still RS256.
3. **Switch the algorithm.** Set `jwt-algorithm = ML-DSA-65`. New tokens are signed with the ML-DSA key. RS256 tokens
   issued earlier stay valid until they expire, so keep the RSA key configured. To go back, set `jwt-algorithm = RS256`.
   Every verifier that pins RS256, including the three services named in step 1, rejects all new tokens from this
   point until it has its own ML-DSA verifier (`fss_utils.mldsa` from 1.8.0 can be reused for that).

Startup fails with an explanation, rather than issuing tokens nobody can verify, if the algorithm is selected without
a key, the public and private keys are not a pair, or the key is of a different ML-DSA parameter set.

An ML-DSA-65 signature is 3309 bytes, against 256 for RSA-2048, so a token grows by roughly 4 KB. Before step 3,
check that everything carrying a token in an `Authorization` header accepts headers of 8 KB and more (nginx:
`large_client_header_buffers`), and that nothing stores tokens in a size-limited field.

## <a name="logging"></a>Logging
Credential Manager logs can be sent to ELK using filebeat and logstash either directly or via Kafka.

### <a name="filebeat"></a>Filebeat Configuration
Filebeat inputs should be configured as follows for Credential Manager. Path should be updated as per the location on the system running Credential Manager.
```
filebeat.inputs:

# Each - is an input. Most options can be set at the input level, so
# you can use different inputs for various configurations.
# Below are the input specific configurations.

- type: log

  # Change to true to enable this input configuration.
  enabled: true

  # Paths that should be crawled and fetched. Glob based paths.
  paths:
    - /opt/CredentialManager/log/credmgr/*.log
```

Filebeat output for logstash
```
output.logstash:
  # The Logstash hosts
  hosts: ["logstash:5044"]

  username: "<username>"
  password: "<password>"

  ssl.certificate_authorities: ["/etc/pki/root/ca.crt"]
```

Filebeat output for kafka
```
output.kafka:
  hosts: ["kafka:9092"]
  topic: "credmgr"
  codec.json:
    pretty: false
```

### <a name="logstash"></a>Logstash Filters
Credential Manager requires following filters to be configured in logstash.
```
filter {
  grok {
        pattern_definitions => { "GREEDYMULTILINE" => "(.|\n)*"
                                 "SYSTIME" => "%{SYSLOGTIMESTAMP}%{SPACE}%{YEAR}" }
        match => {
          "message" => [
                          "%{TIMESTAMP_ISO8601:credmgr_log_timestamp}%{SPACE}-%{SPACE}%{NOTSPACE:credmgr_component}%{SPACE}-%{SPACE}%{NOTSPACE:credmgr_location}%{SPACE}-%{SPACE}%{NOTSPACE:credmgr_log_level}%{SPACE}-%{SPACE}%{GREEDYMULTILINE:credmgr_log_message}",
                       ]
        }
      }
  }
```
Logstash input:
```
  beats {
    port => 5000
  }
   kafka {
            bootstrap_servers => "kafka:9092"
            topics => ["credmgr"]
            codec => json
    }
```

## <a name="metrics"></a>Metrics
Credential Manager is integrated to following metrics collected by Prometheus.
User can view the metrics by `https://<host>/metrics` once the container is running.
- Requests_Received : HTTP Requests received
- Requests_Success : HTTP Requests processed successfully
- Requests_Failed : HTTP Requests failed

### <a name="samples"></a>Sample output
```
# HELP Requests_Received_total HTTP Requests
# TYPE Requests_Received_total counter
Requests_Received_total{endpoint="/certs",method="get"} 1.0
Requests_Received_total{endpoint="/tokens/create",method="post"} 4.0
# HELP Requests_Success_total HTTP Success
# TYPE Requests_Success_total counter
Requests_Success_total{endpoint="/certs",method="get"} 1.0
# HELP Requests_Failed_total HTTP Failures
# TYPE Requests_Failed_total counter
Requests_Failed_total{endpoint="/tokens/create",method="post"} 2.0
```

## <a name="examples"></a>API Examples

### Create Token
```bash
curl -X POST -i "https://<host>/tokens/create?project_id=<uuid>&scope=all&lifetime=4&comment=Create+Token+via+CLI" \
  -H "accept: application/json"
```

### Revoke Token
```bash
curl -X POST -i "https://<host>/tokens/revoke" \
  -H "accept: application/json" \
  -H "Content-Type: application/json" \
  -d '{"type": "refresh_token", "token": "<refresh_token_value>"}'
```

### Create LLM Key (restricted to specific models)
```bash
curl -X POST -i "https://<host>/tokens/create_llm?key_name=my-key&duration=30&models=claude-sonnet,gpt-4" \
  -H "accept: application/json"
```

### CLI Token Flow
```bash
# Open in browser — will redirect through CILogon login, then deliver token to localhost callback
open "https://<host>/credmgr/tokens/create_cli?redirect_uri=http://localhost:12345/callback&scope=all&lifetime=4"
```

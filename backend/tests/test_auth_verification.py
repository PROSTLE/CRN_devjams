"""
tests/test_auth_verification.py — token verification, both signing schemes.

WHY THIS FILE EXISTS
--------------------
The backend rejected every real login with `401 Invalid or expired token`,
and the 146-test suite was entirely green while it happened. Nothing
exercised `get_current_user` against a token shaped like one Supabase
actually issues, so the fact that `algorithms=["HS256"]` cannot verify the
ES256 tokens this project signs was invisible to the tests and only
visible to a person clicking "Begin check-in".

These tests sign tokens with a locally generated EC key and serve the
matching JWKS through the cache's own load hook, so asymmetric
verification is exercised with no network access and no real credential.
"""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from utils import auth_utils
from utils.auth_utils import AuthedUser, get_current_user

KID = "test-signing-key-1"


@pytest.fixture
def ec_key():
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def jwks_loaded(ec_key):
    """Publish the matching public key through the cache's load hook."""
    numbers = ec_key.public_key().public_numbers()

    def b64(value: int) -> str:
        import base64

        return base64.urlsafe_b64encode(value.to_bytes(32, "big")).rstrip(b"=").decode()

    auth_utils.jwks_cache.load_from_jwks(
        {
            "keys": [
                {
                    "alg": "ES256",
                    "crv": "P-256",
                    "kid": KID,
                    "kty": "EC",
                    "use": "sig",
                    "x": b64(numbers.x),
                    "y": b64(numbers.y),
                }
            ]
        }
    )
    yield
    auth_utils.jwks_cache.clear()


@pytest.fixture
def client():
    app = FastAPI()

    @app.get("/whoami")
    async def whoami(user: AuthedUser = Depends(get_current_user)):
        return {"user_id": user.user_id, "role": user.role, "email": user.email}

    return TestClient(app)


def make_es256(ec_key, **claims) -> str:
    payload = {
        "sub": "11111111-2222-3333-4444-555555555555",
        "aud": "authenticated",
        "role": "authenticated",
        "email": "patient@example.com",
        "exp": int(time.time()) + 3600,
    }
    payload.update(claims)
    return jwt.encode(payload, ec_key, algorithm="ES256", headers={"kid": KID})


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# The regression this whole file is named after
# ---------------------------------------------------------------------------

def test_es256_supabase_token_is_accepted(client, ec_key, jwks_loaded):
    """THE BUG: a valid ES256 Supabase token returned 401.

    Supabase projects on asymmetric signing keys — the default for projects
    created with `sb_publishable_` API keys — sign access tokens with ES256.
    The verifier only permitted HS256, so PyJWT raised "The specified alg
    value is not allowed" for every genuine login, which surfaced in the
    browser as `Could not start a session: HTTP 401`.
    """
    resp = client.get("/whoami", headers=auth(make_es256(ec_key)))
    assert resp.status_code == 200, resp.text
    assert resp.json()["user_id"] == "11111111-2222-3333-4444-555555555555"


def test_hs256_legacy_token_still_accepted(client, monkeypatch):
    """Projects on the legacy shared secret must keep working."""
    secret = "legacy-project-jwt-secret"
    monkeypatch.setattr(auth_utils.settings, "SUPABASE_JWT_SECRET", secret)
    token = jwt.encode(
        {"sub": "abc-123", "email": "p@example.com", "exp": int(time.time()) + 3600},
        secret,
        algorithm="HS256",
    )
    resp = client.get("/whoami", headers=auth(token))
    assert resp.status_code == 200, resp.text
    assert resp.json()["user_id"] == "abc-123"


# ---------------------------------------------------------------------------
# Rejections
# ---------------------------------------------------------------------------

def test_expired_token_rejected(client, ec_key, jwks_loaded):
    token = make_es256(ec_key, exp=int(time.time()) - 60)
    assert client.get("/whoami", headers=auth(token)).status_code == 401


def test_token_signed_by_a_different_key_rejected(client, jwks_loaded):
    """A well-formed ES256 token from the wrong issuer must not pass."""
    attacker_key = ec.generate_private_key(ec.SECP256R1())
    token = jwt.encode(
        {"sub": "intruder", "exp": int(time.time()) + 3600},
        attacker_key,
        algorithm="ES256",
        headers={"kid": KID},  # claims our kid, signed with their key
    )
    assert client.get("/whoami", headers=auth(token)).status_code == 401


def test_unknown_kid_rejected_without_network(client, jwks_loaded):
    attacker_key = ec.generate_private_key(ec.SECP256R1())
    token = jwt.encode(
        {"sub": "intruder", "exp": int(time.time()) + 3600},
        attacker_key,
        algorithm="ES256",
        headers={"kid": "some-key-we-never-published"},
    )
    # The cache was freshly loaded, so the forced-refresh cooldown suppresses
    # the network fetch and this resolves to a clean 401.
    assert client.get("/whoami", headers=auth(token)).status_code == 401


def test_alg_none_rejected(client, jwks_loaded):
    """The classic JWT confusion attack: an unsigned token."""
    token = jwt.encode({"sub": "intruder", "exp": int(time.time()) + 3600}, key="", algorithm="none")
    resp = client.get("/whoami", headers=auth(token))
    assert resp.status_code == 401
    assert "algorithm" in resp.json()["detail"].lower()


def test_token_without_sub_rejected(client, ec_key, jwks_loaded):
    token = jwt.encode(
        {"email": "x@y.z", "exp": int(time.time()) + 3600},
        ec_key,
        algorithm="ES256",
        headers={"kid": KID},
    )
    assert client.get("/whoami", headers=auth(token)).status_code == 401


def test_missing_header_is_401_not_403(client):
    resp = client.get("/whoami")
    assert resp.status_code == 401
    assert "Missing bearer token" in resp.json()["detail"]


def test_missing_credential_is_distinguishable_from_invalid(client, ec_key, jwks_loaded):
    """Two different failures must not produce one indistinguishable message.

    Debugging the original 401 was slow precisely because 'no token sent'
    and 'token rejected' looked identical from the client.
    """
    missing = client.get("/whoami").json()["detail"]
    invalid = client.get("/whoami", headers=auth(make_es256(ec_key, exp=1))).json()["detail"]
    assert missing != invalid


# ---------------------------------------------------------------------------
# Role derivation
# ---------------------------------------------------------------------------

def test_postgres_role_claim_is_not_treated_as_an_app_role(client, ec_key, jwks_loaded):
    """`role: authenticated` is a Postgres role, not patient|clinician|admin.

    The previous implementation fell back to `payload["role"]`, which meant
    an ordinary Supabase token produced `AuthedUser.role == "authenticated"`
    — a value `users.role` may not hold, and one that satisfies no
    `require_role` check while looking like a real answer.
    """
    resp = client.get("/whoami", headers=auth(make_es256(ec_key, role="authenticated")))
    assert resp.json()["role"] == "patient"


def test_user_metadata_cannot_be_used_to_self_promote_over_app_metadata(
    client, ec_key, jwks_loaded
):
    """`app_metadata` wins. A user can edit their own `user_metadata`."""
    token = make_es256(
        ec_key,
        app_metadata={"role": "patient"},
        user_metadata={"role": "admin"},
    )
    assert client.get("/whoami", headers=auth(token)).json()["role"] == "patient"


def test_app_metadata_role_is_honoured(client, ec_key, jwks_loaded):
    token = make_es256(ec_key, app_metadata={"role": "clinician"})
    assert client.get("/whoami", headers=auth(token)).json()["role"] == "clinician"


def test_unknown_role_string_falls_back_to_patient(client, ec_key, jwks_loaded):
    token = make_es256(ec_key, app_metadata={"role": "superuser"})
    assert client.get("/whoami", headers=auth(token)).json()["role"] == "patient"

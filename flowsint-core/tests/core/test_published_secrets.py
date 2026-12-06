"""Secrets that shipped in .env.example are public: Flowsint must not run on them."""

import os
import subprocess
import sys

PUBLISHED_AUTH_SECRET = "superscretchangeitplz"
PUBLISHED_VAULT_KEY = "base64:qnHTmwYb+uoygIw9MsRMY22vS5YPchY+QOi/E79GAvM="
OWN_VAULT_KEY = "base64:" + "A" * 43 + "="


def start(auth_secret, vault_key=OWN_VAULT_KEY):
    env = {
        **os.environ,
        "AUTH_SECRET": auth_secret,
        "MASTER_VAULT_KEY_V1": vault_key,
    }
    return subprocess.run(
        [sys.executable, "-c", "import flowsint_core"],
        env=env,
        capture_output=True,
        text=True,
        cwd="/",  # no .env file to load
    )


def test_refuses_the_published_auth_secret():
    result = start(PUBLISHED_AUTH_SECRET)

    assert result.returncode != 0
    assert "AUTH_SECRET" in result.stderr
    assert "openssl rand -hex 32" in result.stderr


def test_starts_with_an_own_auth_secret():
    result = start("a-secret-of-my-own")

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


def test_warns_about_the_published_vault_key():
    result = start("a-secret-of-my-own", PUBLISHED_VAULT_KEY)

    assert result.returncode == 0, result.stderr
    assert "MASTER_VAULT_KEY_V1" in result.stderr

"""Secret generation and storage (FR-013, FR-014; research R5).

- Client secrets are hashed with Argon2id (PHC strings), using ``cryptography``.
- Bearer tokens that fracm itself generates with 256 bits of entropy (registration and initial
  access tokens) are stored as SHA-256 digests. A slow hash adds no security for values that
  are not human-chosen, and a deterministic digest allows an indexed lookup.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
from typing import Final, Protocol

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

__all__ = [
    "Argon2idHasher",
    "SecretHasher",
    "generate_client_id",
    "generate_secret",
    "token_digest",
]

_PHC: Final = re.compile(r"^\$argon2id\$v=19\$m=(\d+),t=(\d+),p=(\d+)\$")


class SecretHasher(Protocol):
    """Hashes and verifies client secrets. Implementations must be constant-time."""

    def hash(self, secret: str) -> str:
        """Return a non-reversible verifier for ``secret``."""
        ...

    def verify(self, secret: str, verifier: str) -> bool:
        """Return whether ``secret`` matches ``verifier``."""
        ...

    def needs_rehash(self, verifier: str) -> bool:
        """Return whether ``verifier`` was made with outdated parameters."""
        ...


class Argon2idHasher:
    """Argon2id hasher. The defaults follow the OWASP 2025 recommendation (19 MiB, t=2, p=1).

    Hashing takes about 20 ms. Call it from a worker thread in async code.
    """

    def __init__(self, *, memory_cost: int = 19456, iterations: int = 2, lanes: int = 1) -> None:
        self.memory_cost = memory_cost
        self.iterations = iterations
        self.lanes = lanes

    def hash(self, secret: str) -> str:
        """Return an Argon2id PHC string for ``secret``."""
        kdf = Argon2id(
            salt=os.urandom(16),
            length=32,
            iterations=self.iterations,
            lanes=self.lanes,
            memory_cost=self.memory_cost,
        )
        return kdf.derive_phc_encoded(secret.encode())

    def verify(self, secret: str, verifier: str) -> bool:
        """Return whether ``secret`` matches the PHC string ``verifier``."""
        try:
            Argon2id.verify_phc_encoded(secret.encode(), verifier)
        except (InvalidKey, ValueError):
            return False
        return True

    def needs_rehash(self, verifier: str) -> bool:
        """Return whether ``verifier`` uses parameters other than this hasher's."""
        match = _PHC.match(verifier)
        if match is None:
            return True
        params = tuple(int(g) for g in match.groups())
        return params != (self.memory_cost, self.iterations, self.lanes)


def generate_secret() -> str:
    """Return a URL-safe random secret with 256 bits of entropy (43 characters)."""
    return secrets.token_urlsafe(32)


def generate_client_id() -> str:
    """Return an unguessable, URL-safe client identifier with 128 bits of entropy."""
    return secrets.token_urlsafe(16)


def token_digest(token: str) -> bytes:
    """Return the SHA-256 digest used to store and look up a bearer token."""
    return hashlib.sha256(token.encode()).digest()

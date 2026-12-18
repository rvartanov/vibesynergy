"""A small software authenticator for the passkey tests (#405): an ES256 key in memory that
answers WebAuthn create/get the way a browser passes them on, as JSON with base64url.

Synthetic only: a fresh key per authenticator, nothing leaves the test.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass, field
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2.cose import ES256
from fido2.utils import websafe_decode, websafe_encode
from fido2.webauthn import (
    AttestationObject,
    AttestedCredentialData,
    AuthenticatorData,
)

FLAG = AuthenticatorData.FLAG


@dataclass
class SoftAuthenticator:
    origin: str
    rp_id: str | None = None  # what the device puts in its data; None: the options' rpId
    user_verified: bool = True
    user_present: bool = True
    counter: int = 0
    step: int = 1  # how much the counter goes up per use (0: a passkey without a counter)
    key: ec.EllipticCurvePrivateKey = field(
        default_factory=lambda: ec.generate_private_key(ec.SECP256R1())
    )
    credential_id: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    user_handle: bytes | None = None
    # An embedded ceremony (an iframe): the browser marks the client data cross-origin and
    # may name the top-level page. None: a top-level ceremony, as every normal sign-in is.
    cross_origin: bool = False
    top_origin: str | None = None

    def _client_data(self, kind: str, challenge: str, origin: str | None) -> bytes:
        data: dict[str, Any] = {
            "type": kind,
            "challenge": challenge,
            "origin": origin or self.origin,
        }
        if self.cross_origin or self.top_origin is not None:
            data["crossOrigin"] = True
        if self.top_origin is not None:
            data["topOrigin"] = self.top_origin
        return json.dumps(data, separators=(",", ":")).encode()

    def _flags(self, *extra: FLAG) -> FLAG:
        flags = FLAG.UP if self.user_present else FLAG(0)
        if self.user_verified:
            flags |= FLAG.UV
        for flag in extra:
            flags |= flag
        return flags

    def create(self, options: dict[str, Any], *, origin: str | None = None) -> dict[str, Any]:
        public = options["publicKey"]
        rp_id = self.rp_id or public["rp"]["id"]
        self.user_handle = websafe_decode(public["user"]["id"])
        cose = ES256.from_cryptography_key(self.key.public_key())
        attested = AttestedCredentialData.create(b"\0" * 16, self.credential_id, cose)
        auth_data = AuthenticatorData.create(
            hashlib.sha256(rp_id.encode()).digest(),
            self._flags(FLAG.AT),
            self.counter,
            attested,
        )
        attestation = AttestationObject.create("none", auth_data, {})
        client = self._client_data("webauthn.create", public["challenge"], origin)
        return {
            "id": websafe_encode(self.credential_id),
            "rawId": websafe_encode(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": websafe_encode(client),
                "attestationObject": websafe_encode(attestation),
            },
            "clientExtensionResults": {},
        }

    def get(self, options: dict[str, Any], *, origin: str | None = None) -> dict[str, Any]:
        public = options["publicKey"]
        rp_id = self.rp_id or public["rpId"]
        self.counter += self.step
        auth_data = AuthenticatorData.create(
            hashlib.sha256(rp_id.encode()).digest(), self._flags(), self.counter
        )
        client = self._client_data("webauthn.get", public["challenge"], origin)
        signature = self.key.sign(
            bytes(auth_data) + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256())
        )
        response: dict[str, Any] = {
            "clientDataJSON": websafe_encode(client),
            "authenticatorData": websafe_encode(auth_data),
            "signature": websafe_encode(signature),
        }
        if self.user_handle is not None:
            response["userHandle"] = websafe_encode(self.user_handle)
        return {
            "id": websafe_encode(self.credential_id),
            "rawId": websafe_encode(self.credential_id),
            "type": "public-key",
            "response": response,
            "clientExtensionResults": {},
        }

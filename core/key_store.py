"""OS-keyring storage for multiple provider credentials."""
from __future__ import annotations

import uuid
import keyring
from .config import AppConfig


SERVICE = "LingoScreen"
LEGACY_USERNAME = "api_key"


class ProviderKeyStore:
    """The settings JSON stores opaque keyring IDs only; credentials stay in keyring."""

    @staticmethod
    def entries(config: AppConfig, provider: str) -> list[tuple[str, str]]:
        ids = (config.key_ids or {}).get(provider, [])
        result = []
        for key_id in ids:
            try:
                secret = keyring.get_password(SERVICE, f"{provider}:{key_id}")
            except keyring.errors.KeyringError:
                raise
            if secret:
                result.append((key_id, secret))
        # Migrate old LingoScreen settings without writing plaintext or changing the old secret.
        if provider == "openai" and not result:
            try:
                legacy = keyring.get_password(SERVICE, LEGACY_USERNAME)
            except keyring.errors.KeyringError:
                raise
            if legacy:
                result.append(("legacy", legacy))
        return result

    @staticmethod
    def add(config: AppConfig, provider: str, secret: str) -> str:
        secret = secret.strip()
        if not secret:
            raise ValueError("Enter an API key first.")
        key_id = uuid.uuid4().hex
        keyring.set_password(SERVICE, f"{provider}:{key_id}", secret)
        config.key_ids = dict(config.key_ids or {})
        ids = list(config.key_ids.get(provider, []))
        if provider == "openai" and not ids:
            try:
                if keyring.get_password(SERVICE, LEGACY_USERNAME):
                    ids.append("legacy")
            except keyring.errors.KeyringError:
                keyring.delete_password(SERVICE, f"{provider}:{key_id}")
                raise
        ids.append(key_id)
        config.key_ids[provider] = ids
        try:
            config.save()
        except OSError:
            ids.remove(key_id)
            keyring.delete_password(SERVICE, f"{provider}:{key_id}")
            raise
        return key_id

    @staticmethod
    def remove(config: AppConfig, provider: str, key_id: str) -> None:
        if key_id == "legacy" and provider == "openai":
            try:
                keyring.delete_password(SERVICE, LEGACY_USERNAME)
            except keyring.errors.PasswordDeleteError:
                pass
        else:
            try:
                keyring.delete_password(SERVICE, f"{provider}:{key_id}")
            except keyring.errors.PasswordDeleteError:
                pass
        config.key_ids = dict(config.key_ids or {})
        config.key_ids[provider] = [item for item in config.key_ids.get(provider, []) if item != key_id]
        config.save()

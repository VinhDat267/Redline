from __future__ import annotations

import hashlib


def normalize_email(email: str) -> str:
    return email.strip().lower()


def email_log_hash(email: str) -> str:
    return hashlib.sha256(normalize_email(email).encode("utf-8")).hexdigest()[:12]

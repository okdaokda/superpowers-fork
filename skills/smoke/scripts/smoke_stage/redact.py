"""Masking the smoke secrets in everything the stage writes or prints.

Every value from .env.smoke at least MIN_LEN long (except public_env) is a
secret here. Besides the value itself, the forms it tends to leak in:
  - URL-encoded (a bot token inside a Bot API URL, a password in a DSN);
  - the password of a URL value on its own ("password authentication failed");
  - the part after the colon of a bot token (`123456:AA...`), which some
    libraries print without the numeric id.
Longer forms are replaced first, so a token never ends up half-masked.
"""

from __future__ import annotations

import re
from urllib.parse import quote, urlsplit

MIN_LEN = 6


def _forms(value: str) -> set[str]:
    forms = {value, quote(value, safe=""), quote(value)}
    try:
        parts = urlsplit(value)
        if parts.scheme and parts.password:
            forms.add(parts.password)
    except ValueError:
        pass
    m = re.fullmatch(r"\d+:([A-Za-z0-9_-]{16,})", value)
    if m:
        forms.add(m.group(1))
    return {f for f in forms if len(f) >= MIN_LEN}


class Redactor:
    def __init__(self, env: dict[str, str], public: list[str] | tuple[str, ...] = ()):
        pairs: dict[str, str] = {}
        for name, value in env.items():
            if name in public or len(value) < MIN_LEN:
                continue
            for form in _forms(value):
                pairs.setdefault(form, name)
        self._pairs = sorted(pairs.items(), key=lambda kv: -len(kv[0]))

    def __call__(self, text: str) -> str:
        for form, name in self._pairs:
            if form in text:
                text = text.replace(form, f"«SMOKE:{name}»")
        return text

    def values(self) -> list[str]:
        return [form for form, _ in self._pairs]

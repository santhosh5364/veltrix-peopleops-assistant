from __future__ import annotations

import re


EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
PHONE_RE = re.compile(
    r"(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{2,4}\)?[\s-]?)?\d{3,4}[\s-]?\d{3,4}"
)


def mask_email(email: str) -> str:
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if not local:
        return f"***@{domain}"
    return f"{local[0]}***@{domain}"


def redact_personal_data_for_logs(text: str) -> str:
    def replace_email(match: re.Match[str]) -> str:
        return mask_email(match.group(0))

    redacted = EMAIL_RE.sub(replace_email, text)
    redacted = PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    return redacted
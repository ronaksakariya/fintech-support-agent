"""Shared boundary for CLI, API and optional telemetry."""
import re
from hashlib import sha256

RECORD_ID = re.compile(r"\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b", re.I)
PAYMENT_CODE = re.compile(r"\bTX-[\da-f]{24}\b", re.I)
_REFERENCES = re.compile(f"({RECORD_ID.pattern}|{PAYMENT_CODE.pattern})", re.I)


def hide_references(text: str) -> str:
    return RECORD_ID.sub("[reference]", PAYMENT_CODE.sub("[payment reference]", text))


_CARD_NUMBER = re.compile(r"(?<!\d)(?:\d[ \t\u00a0-]?){12,18}\d(?!\d)")
_VALUE_SEPARATOR = r"\s*(?:(?:is\b\s*[:=]?|[:=])\s*)?"
_OTP = re.compile(r"\b(?:otp|verification code|one[- ]time (?:password|passcode))"
                  + _VALUE_SEPARATOR + r"\d{4,8}\b", re.I)
_PIN = re.compile(r"\b(pin|cvv|cvc)" + _VALUE_SEPARATOR + r"\d{3,8}\b", re.I)
_PASSWORD = re.compile(r"\bpassword\s*(?:is\b\s*[:=]?|[:=])\s*\S+", re.I)

def mask_sensitive_text(message: str) -> str:
    message = _OTP.sub("OTP [REDACTED]", message)
    message = _PIN.sub(r"\1 [REDACTED]", message)
    message = _PASSWORD.sub("password [REDACTED]", message)
    # A valid UUID can contain 13 consecutive digits across its hyphens.
    # Keep exact lookup keys locally. hide_references removes them from model inputs.
    parts = _REFERENCES.split(message)
    for i in range(0, len(parts), 2):
        parts[i] = _CARD_NUMBER.sub("[CARD NUMBER REDACTED]", parts[i])
    return "".join(parts)


def mask_trace(*, data):
    """Keep span names, timing and usage. Drop inputs, outputs and arbitrary metadata."""
    return {} if isinstance(data, dict) else "[REDACTED]"


def trace_id(value: str) -> str:
    return sha256(value.encode()).hexdigest()[:32]

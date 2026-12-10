"""Masks secrets before text is written to a record: known token shapes, private keys with their body, Bearer tokens, and NAME=value or NAME: value pairs whose name says secret.
Used by the run record and the audit log, so a model reply, a command line or a document line that holds a secret is stored as [masked]. The patterns are the ones the diff scan uses."""
import re

SECRETS = [
    ("AWS access key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("GitHub token", r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    ("Slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    ("JSON web token", r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
]
KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)  # a record keeps only the first characters of a reply, so the end line may be missing
BEARER = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]{16,}")
NAME = re.compile(r"(?i)\b([\w.-]*(?:password|passwd|secret|token|api[_-]?key|private[_-]?key)[\w.-]*)(\s*[=:]\s*)(\S+)")


def mask(text):
    text = KEY_BLOCK.sub("[masked]", text)
    for _, rx in SECRETS:
        text = re.sub(rx, "[masked]", text)
    text = BEARER.sub(lambda m: m.group(1) + "[masked]", text)
    return NAME.sub(lambda m: m.group(1) + m.group(2) + "[masked]", text)


def deep(x):
    """mask() applied to every string inside nested dicts and lists; keys and other values are left alone."""
    if isinstance(x, str):
        return mask(x)
    if isinstance(x, dict):
        return {k: deep(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [deep(v) for v in x]
    return x

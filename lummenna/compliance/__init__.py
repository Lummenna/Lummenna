"""Compliance sub-package — safety scanning and PII redaction.

Only basic PII detection (safety_scan_chunk) is available in Community.
RTBF and audit trail features are not part of the Community edition.
"""

from lummenna.compliance.safety_forgetting import (
    PII_PATTERNS,
    safety_scan_chunk,
)

__all__ = [
    "PII_PATTERNS",
    "safety_scan_chunk",
]

"""Compliance sub-package — safety scanning and PII redaction only.

NOTE: RTBF and audit trail features (safety_forget_chunk, get_recent_audit_events)
have been removed from Community edition. These are Pro-only features.
Only basic PII detection (safety_scan_chunk) is available in Community.
"""

from lummenna.compliance.safety_forgetting import (
    PII_PATTERNS,
    safety_scan_chunk,
)

__all__ = [
    "PII_PATTERNS",
    "safety_scan_chunk",
]

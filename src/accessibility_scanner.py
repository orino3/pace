"""
Automated accessibility scanning utilities.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass
class AccessibilityScanResult:
    """Summarized output from axe-core/WAVE scans."""

    url: str
    accessibility_score: Optional[str]
    total_violations: Optional[int]
    violation_counts: dict
    top_violation_categories: List[str]
    raw_report_path: Optional[str] = None


class AccessibilityScanner:
    """Runs headless browser scans and normalizes their output."""

    def __init__(self, runner: str = "axe-core") -> None:
        self.runner = runner

    def scan(self, url: str) -> AccessibilityScanResult:
        """
        Execute the configured scanner against the provided URL.

        Implementation details to add:
        - Launch Playwright/Puppeteer, inject axe-core, collect violations.
        - Derive a WCAG score (AA/AAA or percentage) from the findings.
        - Persist full HTML/JSON outputs for debugging.
        """
        raise NotImplementedError

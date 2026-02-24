"""
Aggregating per-service API costs and daily metrics.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List


@dataclass
class CostEvent:
    """Single API interaction or unit of cost."""

    service: str
    action: str
    units: float
    cost_usd: float
    metadata: Dict[str, str] = field(default_factory=dict)


@dataclass
class DailyCostReport:
    """Structured output matching the requirement spec."""

    date: date
    cases_processed: int
    enrichment_success_rate: float
    api_costs: Dict[str, Dict[str, float]]
    total_daily_cost: float
    cost_per_lead: float
    failed_enrichments: int
    failure_reasons: Dict[str, int]


class CostTracker:
    """Collects cost events and produces the final JSON report."""

    def __init__(self, run_date: date) -> None:
        self.run_date = run_date
        self.events: List[CostEvent] = []
        self.aggregate: Dict[str, Dict[str, float]] = {}

    def record(self, event: CostEvent) -> None:
        """Store a cost event and update totals."""
        if not isinstance(event, CostEvent):
            raise TypeError("record() expects a CostEvent instance.")

        self.events.append(event)
        bucket = self.aggregate.setdefault(
            event.service,
            {"calls": 0, "units": 0.0, "cost_usd": 0.0},
        )
        bucket["calls"] += 1
        bucket["units"] += float(event.units or 0.0)
        bucket["cost_usd"] += float(event.cost_usd or 0.0)

        for key, value in (event.metadata or {}).items():
            bucket[key] = self._merge_metric(bucket.get(key), value)

    def build_report(
        self,
        cases_processed: int,
        enrichment_success_rate: float,
        failure_reasons: Dict[str, int],
    ) -> DailyCostReport:
        """
        Collapse tracked data into the JSON structure required by the spec.
        """
        total_daily_cost = sum(service_stats.get("cost_usd", 0.0) for service_stats in self.aggregate.values())
        failed_enrichments = sum(failure_reasons.values())
        cost_per_lead = total_daily_cost / cases_processed if cases_processed else 0.0

        return DailyCostReport(
            date=self.run_date,
            cases_processed=cases_processed,
            enrichment_success_rate=enrichment_success_rate,
            api_costs=self.aggregate.copy(),
            total_daily_cost=round(total_daily_cost, 4),
            cost_per_lead=round(cost_per_lead, 4),
            failed_enrichments=failed_enrichments,
            failure_reasons=failure_reasons,
        )

    def save_report(self, destination, report: DailyCostReport) -> Path:
        """Write report JSON to disk and return its path."""
        destination = Path(destination)
        if destination.is_dir() or destination.suffix == "":
            filename = f"cost_report_{report.date.isoformat()}.json"
            destination = destination / filename

        destination.parent.mkdir(parents=True, exist_ok=True)

        payload = asdict(report)
        payload["date"] = report.date.isoformat()

        destination.write_text(json.dumps(payload, indent=2))
        return destination

    @staticmethod
    def _merge_metric(current, new_value):
        try:
            numeric_value = float(new_value)
        except (TypeError, ValueError):
            return new_value

        if current is None:
            return numeric_value

        try:
            return float(current) + numeric_value
        except (TypeError, ValueError):
            return numeric_value

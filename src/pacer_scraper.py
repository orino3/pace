"""
PACER API integration and case normalization logic.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set

import requests

try:
    import yaml
except ImportError as exc:  # pragma: no cover - configuration loading is mandatory
    raise ImportError("PyYAML is required to load PACER configuration.") from exc

try:
    from .cost_tracker import CostEvent
except Exception:  # pragma: no cover - cost tracking is optional during early dev
    CostEvent = None


from dotenv import load_dotenv

load_dotenv()


@dataclass
class CaseRecord:
    """Normalized representation of a lawsuit extracted from PACER."""

    case_number: str
    filing_date: datetime
    defendant_name: str
    court_district: str
    case_status: str
    nature_of_suit: Optional[str]
    plaintiff_name: Optional[str]
    plaintiff_attorney: Optional[str]
    case_description: Optional[str]
    pacer_url: Optional[str]
    initial_business_states: List[str] = field(default_factory=list)
    raw_payload_path: Optional[Path] = None


@dataclass
class CaseBatch:
    """Bundle of case records plus bookkeeping metadata."""

    records: List[CaseRecord] = field(default_factory=list)
    generated_at: datetime = field(default_factory=datetime.utcnow)
    source_cursor: Optional[str] = None

    def save_summary(self, destination: Path) -> Path:
        """
        Persist a JSON summary file and return its path.
        """

        destination = Path(destination)
        if destination.is_dir() or destination.suffix == "":
            filename = f"pacer_cases_{self.generated_at.strftime('%Y%m%dT%H%M%SZ')}.json"
            destination = destination / filename

        destination.parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "generated_at": self.generated_at.replace(tzinfo=timezone.utc).isoformat()
            if self.generated_at.tzinfo is None
            else self.generated_at.isoformat(),
            "source_cursor": self.source_cursor,
            "total_records": len(self.records),
            "records": [self._serialize_record(record) for record in self.records],
        }

        destination.write_text(json.dumps(payload, indent=2))
        return destination

    @staticmethod
    def _serialize_record(record: CaseRecord) -> Dict:
        record_dict = asdict(record)
        record_dict["filing_date"] = record.filing_date.isoformat()
        if record.raw_payload_path is not None:
            record_dict["raw_payload_path"] = str(record.raw_payload_path)
        return record_dict


class PacerApiError(Exception):
    """Base exception for PACER API issues."""

    def __init__(self, message: str, status_code: Optional[int] = None, response_text: Optional[str] = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response_text = response_text


class AuthenticationError(PacerApiError):
    """Raised when authentication fails."""


class UnauthorizedError(PacerApiError):
    """Raised for expired or invalid tokens."""


class RateLimitError(PacerApiError):
    """Raised when PACER signals rate limiting."""


class BadRequestError(PacerApiError):
    """Raised when PACER rejects our parameters."""


class ReportNotFoundError(PacerApiError):
    """Raised when a case locator report cannot be retrieved."""


COURT_STATE_MAP = {
    "00PCL": (),
    "01BAP": ("RI", "MA", "NH", "ME", "PR"),
    "01CA": ("RI", "MA", "NH", "ME", "PR"),
    "02CA": ("NY", "CT", "VT"),
    "03CA": ("VI", "PA", "DE", "NJ"),
    "04CA": ("VA", "WV", "NC", "MD", "SC"),
    "05CA": ("MS", "LA", "TX"),
    "06CA": ("MI", "TN", "OH", "KY"),
    "07CA": ("IN", "WI", "IL"),
    "08CA": ("MO", "MN", "NE", "ND", "IA", "SD", "AR"),
    "09BAP": ("HI", "MT", "WA", "AZ", "GU", "CA", "NV", "OR", "AK", "ID", "MP"),
    "09CA": ("HI", "MT", "WA", "AZ", "GU", "CA", "NV", "OR", "AK", "ID", "MP"),
    "10BAP": ("NM", "UT", "WY", "KS", "CO", "OK"),
    "10CA": ("NM", "UT", "WY", "KS", "CO", "OK"),
    "11CA": ("AL", "FL", "GA"),
    "1DCCA": ("DC",),
    "AKBK": ("AK",),
    "AKDC": ("AK",),
    "ALMBK": ("AL",),
    "ALMDC": ("AL",),
    "ALNBK": ("AL",),
    "ALNDC": ("AL",),
    "ALSBK": ("AL",),
    "ALSDC": ("AL",),
    "AREBK": ("AR",),
    "AREDC": ("AR",),
    "ARWBK": ("AR",),
    "ARWDC": ("AR",),
    "AZBK": ("AZ",),
    "AZDC": ("AZ",),
    "CACBK": ("CA",),
    "CACDC": ("CA",),
    "CAEBK": ("CA",),
    "CAEDC": ("CA",),
    "CAFC": (),
    "CANBK": ("CA",),
    "CANDC": ("CA",),
    "CASBK": ("CA",),
    "CASDC": ("CA",),
    "CITDC": (),
    "COBK": ("CO",),
    "CODC": ("CO",),
    "CTBK": ("CT",),
    "CTDC": ("CT",),
    "DCBK": ("DC",),
    "DCDC": ("DC",),
    "DEBK": ("DE",),
    "DEDC": ("DE",),
    "FLMBK": ("FL",),
    "FLMDC": ("FL",),
    "FLNBK": ("FL",),
    "FLNDC": ("FL",),
    "FLSBK": ("FL",),
    "FLSDC": ("FL",),
    "GAMBK": ("GA",),
    "GAMDC": ("GA",),
    "GANBK": ("GA",),
    "GANDC": ("GA",),
    "GASBK": ("GA",),
    "GASDC": ("GA",),
    "GUBK": ("GU",),
    "GUDC": ("GU",),
    "HIBK": (),
    "HIDC": (),
    "IANBK": ("IA",),
    "IANDC": ("IA",),
    "IASBK": ("IA",),
    "IASDC": ("IA",),
    "IDBK": ("ID",),
    "IDDC": ("ID",),
    "ILCBK": ("IL",),
    "ILCDC": ("IL",),
    "ILNBK": ("IL",),
    "ILNDC": ("IL",),
    "ILSBK": ("IL",),
    "ILSDC": ("IL",),
    "INNBK": ("IN",),
    "INNDC": ("IN",),
    "INSBK": ("IN",),
    "INSDC": ("IN",),
    "JPMLDC": (),
    "KSBK": ("KS",),
    "KSDC": ("KS",),
    "KYEBK": ("KY",),
    "KYEDC": ("KY",),
    "KYWBK": ("KY",),
    "KYWDC": ("KY",),
    "LAEBK": ("LA",),
    "LAEDC": ("LA",),
    "LAMBK": ("LA",),
    "LAMDC": ("LA",),
    "LAWBK": ("LA",),
    "LAWDC": ("LA",),
    "MABK": ("MA",),
    "MADC": ("MA",),
    "MDBK": ("MD",),
    "MDDC": ("MD",),
    "MEBK": ("ME",),
    "MEDC": ("ME",),
    "MIEBK": ("MI",),
    "MIEDC": ("MI",),
    "MIWBK": ("MI",),
    "MIWDC": ("MI",),
    "MNBK": ("MN",),
    "MNDC": ("MN",),
    "MOEBK": ("MO",),
    "MOEDC": ("MO",),
    "MOWBK": ("MO",),
    "MOWDC": ("MO",),
    "MSNBK": ("MS",),
    "MSNDC": ("MS",),
    "MSSBK": ("MS",),
    "MSSDC": ("MS",),
    "MTBK": ("MT",),
    "MTDC": ("MT",),
    "NCEBK": ("NC",),
    "NCEDC": ("NC",),
    "NCMBK": ("NC",),
    "NCMDC": ("NC",),
    "NCWBK": ("NC",),
    "NCWDC": ("NC",),
    "NDBK": ("ND",),
    "NDDC": ("ND",),
    "NEBK": ("NE",),
    "NEDC": ("NE",),
    "NHBK": ("NH",),
    "NHDC": ("NH",),
    "NJBK": ("NJ",),
    "NJDC": ("NJ",),
    "NMBK": ("NM",),
    "NMDC": ("NM",),
    "NMIBK": (),
    "NMIDC": (),
    "NVBK": ("NV",),
    "NVDC": ("NV",),
    "NYEBK": ("NY",),
    "NYEDC": ("NY",),
    "NYNBK": ("NY",),
    "NYNDC": ("NY",),
    "NYSBK": ("NY",),
    "NYSDC": ("NY",),
    "NYWBK": ("NY",),
    "NYWDC": ("NY",),
    "OHNBK": ("OH",),
    "OHNDAD": (),
    "OHNDC": ("OH",),
    "OHSBK": ("OH",),
    "OHSDC": ("OH",),
    "OKEBK": ("OK",),
    "OKEDC": ("OK",),
    "OKNBK": ("OK",),
    "OKNDC": ("OK",),
    "OKWBK": ("OK",),
    "OKWDC": ("OK",),
    "ORBK": ("OR",),
    "ORDC": ("OR",),
    "PAEBK": ("PA",),
    "PAEDC": ("PA",),
    "PAMBK": ("PA",),
    "PAMDC": ("PA",),
    "PAWBK": ("PA",),
    "PAWDC": ("PA",),
    "PRBK": ("PR",),
    "PRDC": ("PR",),
    "RIBK": ("RI",),
    "RIDC": ("RI",),
    "SCBK": ("SC",),
    "SCDC": ("SC",),
    "SCOTUS": (),
    "SDBK": ("SD",),
    "SDDC": ("SD",),
    "TNEBK": ("TN",),
    "TNEDC": ("TN",),
    "TNMBK": ("TN",),
    "TNMDC": ("TN",),
    "TNWBK": ("TN",),
    "TNWDC": ("TN",),
    "TXEBK": ("TX",),
    "TXEDC": ("TX",),
    "TXNBK": ("TX",),
    "TXNDC": ("TX",),
    "TXSBK": ("TX",),
    "TXSDC": ("TX",),
    "TXWBK": ("TX",),
    "TXWDC": ("TX",),
    "USFCC": (),
    "UTBK": ("UT",),
    "UTDC": ("UT",),
    "VAEBK": ("VA",),
    "VAEDC": ("VA",),
    "VAWBK": ("VA",),
    "VAWDC": ("VA",),
    "VIBK": ("VI",),
    "VIDC": ("VI",),
    "VTBK": ("VT",),
    "VTDC": ("VT",),
    "WAEBK": ("WA",),
    "WAEDC": ("WA",),
    "WAWBK": ("WA",),
    "WAWDC": ("WA",),
    "WIEBK": ("WI",),
    "WIEDC": ("WI",),
    "WIWBK": ("WI",),
    "WIWDC": ("WI",),
    "WVNBK": ("WV",),
    "WVNDC": ("WV",),
    "WVSBK": ("WV",),
    "WVSDC": ("WV",),
    "WYBK": ("WY",),
    "WYDC": ("WY",),
}


class PACERScraper:
    """
    Handles queries to Case Locator and Docket APIs, and tracks associated costs.
    """

    def __init__(
        self,
        credential_alias: str,
        output_root: Path,
        *,
        config_path: Optional[Path] = None,
        cost_tracker=None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.credential_alias = credential_alias
        self.output_root = Path(output_root)
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.logger = logger or logging.getLogger(__name__)
        self.cost_tracker = cost_tracker

        self._config = self._load_config(config_path)
        self._session = requests.Session()
        self._session.headers.update({"Accept": "application/json", "Content-Type": "application/json"})
        self._token: Optional[str] = None

        self._retry_attempts = int(self._config.get("retry", {}).get("attempts", 3))
        self._retry_backoff = float(self._config.get("retry", {}).get("base_delay_seconds", 5))
        self._retry_jitter = float(self._config.get("retry", {}).get("jitter_seconds", 1))
        self._timeout = int(self._config.get("session", {}).get("timeout_seconds", 30))

        storage_cfg = self._config.get("storage", {})
        self._raw_payload_dir = self.output_root / storage_cfg.get("raw_payload_subdir", "raw/pacer")
        self._raw_payload_dir.mkdir(parents=True, exist_ok=True)

        self._env = self._config.get("environment", "qa")
        base_urls = self._config.get("base_urls", {})
        env_config = base_urls.get(self._env)
        if not env_config:
            raise ValueError(f"Unknown PACER environment '{self._env}'. Check config/api_config.yaml")
        self._auth_base = env_config["auth"]
        self._pcl_base = env_config["pcl"]
        self._portal_base_url = self._config.get("portal_base_url", "https://pacer.uscourts.gov")

        self._endpoints = self._config.get("endpoints", {})
        self._defaults = self._config.get("defaults", {})
        self._cost_cfg = self._config.get("cost", {"per_page_usd": 0.1, "estimated_pages_per_case": 1})

        self._credentials = self._resolve_credentials(credential_alias)

    # --------------------------------------------------------------------- #
    # Public interface
    # --------------------------------------------------------------------- #
    def fetch_new_cases(
        self,
        since: datetime,
        limit: Optional[int] = None,
        nature_of_suit_codes: Iterable[str] = ("446",),
    ) -> CaseBatch:
        """
        Query PACER and return normalized cases.
        """

        self.logger.info("Starting PACER fetch | since=%s limit=%s", since.isoformat(), limit)
        self._authenticate_if_needed()

        lookback_end = datetime.now(timezone.utc)
        nature_codes = list(nature_of_suit_codes) or self._defaults.get("nature_of_suit_codes", [])
        search_payload = self._build_search_payload(since, lookback_end, nature_codes, limit)

        records: List[CaseRecord] = []
        total_api_pages = 0
        total_billed_pages = 0
        total_cost_usd = 0.0
        page_number = 0
        fetched = 0
        source_cursor = None

        while True:
            response = self._search_cases(search_payload, page_number)
            pages, cost = self._extract_receipt_metrics(response.get("receipt"))
            total_billed_pages += pages
            total_cost_usd += cost
            page_info = response.get("pageInfo", {})
            content = response.get("content", [])
            self.logger.debug(
                "Fetched page %s | elements=%s total=%s",
                page_number,
                len(content),
                page_info.get("totalElements"),
            )

            if not content:
                break

            for item in content:
                try:
                    record = self._parse_case_details(item)
                except Exception as exc:  # pragma: no cover - defensive logging
                    self.logger.exception("Failed to parse PACER case payload: %s", exc)
                    continue

                record.raw_payload_path = self._persist_raw_payload(item, record.case_number)
                records.append(record)
                fetched += 1
                if limit and fetched >= limit:
                    break

            total_api_pages += 1
            source_cursor = page_info.get("nextPageNumber") or page_info.get("number", page_number)

            if limit and fetched >= limit:
                break

            total_pages = page_info.get("totalPages")
            if total_pages is not None and page_number >= (int(total_pages) - 1):
                break

            page_number += 1

        batch = CaseBatch(records=records, source_cursor=str(source_cursor) if source_cursor is not None else None)
        self._track_costs(
            api_calls=total_api_pages,
            records=len(records),
            billed_pages=total_billed_pages,
            billed_cost=total_cost_usd,
        )
        self.logger.info("PACER fetch complete | records=%s cursor=%s", len(records), batch.source_cursor)
        return batch

    # --------------------------------------------------------------------- #
    # Internal helpers
    # --------------------------------------------------------------------- #
    def _load_config(self, config_path: Optional[Path]) -> Dict:
        root = Path(config_path) if config_path else Path(__file__).resolve().parents[1] / "config" / "api_config.yaml"
        if not root.exists():
            raise FileNotFoundError(f"Missing PACER config file at {root}")
        with root.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        pacer_config = data.get("pacer")
        if not pacer_config:
            raise ValueError("pacer section missing from config/api_config.yaml")
        return pacer_config

    def _resolve_credentials(self, alias: str) -> Dict[str, Optional[str]]:
        alias_cfg = self._config.get("credential_aliases", {}).get(alias)
        if not alias_cfg:
            raise ValueError(f"Credential alias '{alias}' not defined in config/api_config.yaml")

        def _get_env(name: Optional[str]) -> Optional[str]:
            return os.getenv(name) if name else None

        credentials = {
            "username": _get_env(alias_cfg.get("username_env")),
            "password": _get_env(alias_cfg.get("password_env")),
            "client_code": _get_env(alias_cfg.get("client_code_env")),
            "otp": _get_env(alias_cfg.get("otp_env")),
        }

        if not credentials["username"] or not credentials["password"]:
            raise AuthenticationError(
                "PACER credentials are missing. "
                "Set the environment variables defined in config/api_config.yaml."
            )
        return credentials

    # Authentication ------------------------------------------------------ #
    def _authenticate_if_needed(self) -> None:
        if self._token:
            return

        payload = {
            "loginId": self._credentials["username"],
            "password": self._credentials["password"],
        }
        if self._credentials.get("client_code"):
            payload["clientCode"] = self._credentials["client_code"]
        if self._credentials.get("otp"):
            payload["otpCode"] = self._credentials["otp"]

        endpoint = self._auth_base + self._endpoints.get("authenticate", "/services/cso-auth")
        response = self._session.post(endpoint, json=payload, timeout=self._timeout)

        if response.status_code >= 400:
            raise AuthenticationError("Authentication failed", response.status_code, response.text)

        data = response.json()
        if data.get("loginResult") != "0" or "nextGenCSO" not in data:
            raise AuthenticationError("PACER auth response missing token", response.status_code, response.text)

        self._token = data["nextGenCSO"]
        self._session.headers.update({"X-NEXT-GEN-CSO": self._token})
        self.logger.info("Authenticated with PACER using alias '%s'", self.credential_alias)

    def _handle_unauthorized(self) -> None:
        self.logger.warning("PACER token expired; re-authenticating.")
        self._token = None
        self._session.headers.pop("X-NEXT-GEN-CSO", None)
        self._authenticate_if_needed()

    # Requests ------------------------------------------------------------ #
    def _search_cases(self, payload: Dict, page: int) -> Dict:
        endpoint = self._endpoints.get("case_search", "/pcl-public-api/rest/cases/find")
        sort_params = self._defaults.get("sort", [])
        sort_query = "".join([f"&sort={entry}" for entry in sort_params]) if sort_params else ""
        url = f"{self._pcl_base}{endpoint}?page={page}{sort_query}"
        return self._request("POST", url, json=payload)

    def _request(self, method: str, url: str, **kwargs) -> Dict:
        last_error: Optional[Exception] = None
        for attempt in range(1, self._retry_attempts + 1):
            try:
                response = self._session.request(method, url, timeout=self._timeout, **kwargs)
                if response.status_code == 401:
                    self._handle_unauthorized()
                    continue
                if response.status_code == 429:
                    raise RateLimitError("PACER rate limit encountered", 429, response.text)
                if response.status_code == 404:
                    raise ReportNotFoundError("PACER resource not found", 404, response.text)
                if response.status_code in (400, 406):
                    raise BadRequestError("Invalid PACER request parameters", response.status_code, response.text)
                response.raise_for_status()
                if response.status_code == 204:
                    return {}
                return response.json()
            except PacerApiError as api_exc:
                last_error = api_exc
                self.logger.warning("PACER API error (attempt %s/%s): %s", attempt, self._retry_attempts, api_exc)
            except requests.RequestException as http_exc:
                last_error = http_exc
                self.logger.warning(
                    "HTTP error during PACER request (attempt %s/%s): %s", attempt, self._retry_attempts, http_exc
                )

            if attempt < self._retry_attempts:
                backoff = self._retry_backoff * math.pow(2, attempt - 1)
                jitter = random.uniform(-self._retry_jitter, self._retry_jitter)
                time.sleep(max(0.5, backoff + jitter))
        assert last_error is not None  # for type checkers
        raise last_error

    # Parsing ------------------------------------------------------------- #
    def _parse_case_details(self, docket_payload: Dict) -> CaseRecord:
        info = docket_payload.get("caseInformation") or docket_payload

        case_number = self._first_non_empty(
            info.get("caseNumberFull"),
            info.get("caseNumber"),
            info.get("caseNumberDisplay"),
            info.get("caseId"),
            docket_payload.get("caseNumberFull"),
            docket_payload.get("caseNumber"),
        )
        if not case_number:
            raise ValueError("Case payload missing case number.")

        filing_date = self._parse_datetime(
            info.get("dateFiled") or info.get("filingDate") or info.get("dateFiledFrom")
        )
        defendant_name = self._extract_defendant(info, docket_payload)
        plaintiff_name = self._extract_party_name(docket_payload, ("plaintiff", "petitioner"))
        plaintiff_attorney = self._extract_attorney(docket_payload)
        court_district = self._derive_court_display(info)
        case_status = self._first_non_empty(info.get("caseStatus"), info.get("status"), "unknown")
        case_description = self._first_non_empty(
            docket_payload.get("caseDescription"),
            info.get("cause"),
            info.get("briefDescription"),
            info.get("caseSummary"),
        )
        nature_of_suit = self._first_non_empty(info.get("natureOfSuit"), docket_payload.get("natureOfSuit"))
        pacer_url = self._first_non_empty(
            docket_payload.get("caseLink"),
            info.get("caseLink"),
            docket_payload.get("pacerUrl"),
            info.get("pacerCaseLocatorUrl"),
            self._build_pacer_url(case_number),
        )
        initial_states = self._collect_court_states(info.get("courtId"))

        return CaseRecord(
            case_number=case_number,
            filing_date=filing_date,
            defendant_name=defendant_name,
            court_district=court_district,
            case_status=case_status,
            nature_of_suit=nature_of_suit,
            plaintiff_name=plaintiff_name,
            plaintiff_attorney=plaintiff_attorney,
            case_description=case_description,
            pacer_url=pacer_url,
            initial_business_states=initial_states,
        )

    @staticmethod
    def _first_non_empty(*values) -> Optional[str]:
        for value in values:
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    def _derive_court_display(self, info: Dict) -> str:
        return (
            self._first_non_empty(info.get("courtName"), info.get("court"), info.get("courtId"))
            or "Unknown Court"
        )

    def _extract_defendant(self, info: Dict, payload: Dict) -> str:
        direct = self._first_non_empty(
            info.get("defendant"),
            info.get("defendantName"),
            info.get("caseCaption"),
        )
        if direct:
            return direct
        case_title = self._first_non_empty(info.get("caseTitle"), payload.get("caseTitle"), "")
        if "v." in case_title.lower():
            parts = re.split(r"\sv\.?\s", case_title, flags=re.IGNORECASE)
            if len(parts) == 2:
                return parts[1].strip()
        return case_title or "Unknown Defendant"

    def _extract_party_name(self, payload: Dict, roles: Sequence[str]) -> Optional[str]:
        parties = payload.get("parties") or payload.get("participants")
        if not parties:
            return None
        normalized = []
        if isinstance(parties, dict):
            for value in parties.values():
                if isinstance(value, list):
                    normalized.extend(value)
        elif isinstance(parties, list):
            normalized = parties

        for entry in normalized:
            if not isinstance(entry, dict):
                continue
            role = str(entry.get("partyRole") or entry.get("type") or entry.get("partyType") or "").lower()
            if any(keyword in role for keyword in roles):
                return self._first_non_empty(entry.get("partyName"), entry.get("name"), entry.get("description"))
        return None

    def _extract_attorney(self, payload: Dict) -> Optional[str]:
        attorneys = payload.get("attorneys") or payload.get("participants")
        if isinstance(attorneys, list):
            for entry in attorneys:
                if not isinstance(entry, dict):
                    continue
                role = str(entry.get("role") or entry.get("partyRole") or "").lower()
                if "attorney" in role or "counsel" in role:
                    return self._first_non_empty(entry.get("name"), entry.get("displayName"))
        return None

    def _collect_court_states(self, court_id: Optional[str]) -> List[str]:
        seen: Set[str] = set()
        ordered_states: List[str] = []

        for state in self._states_from_court_id(court_id):
            if state and state not in seen:
                seen.add(state)
                ordered_states.append(state)

        return ordered_states


    def _states_from_court_id(self, court_id: Optional[str]) -> List[str]:
        if not court_id:
            return []
        code = str(court_id).strip().upper()
        mapped_states = COURT_STATE_MAP.get(code)
        if mapped_states:
            return list(mapped_states)
        return []

    def _build_pacer_url(self, case_number: str) -> str:
        return f"{self._portal_base_url}/case-search?caseNumber={case_number}"

    def _parse_datetime(self, raw_value: Optional[str]) -> datetime:
        if isinstance(raw_value, datetime):
            return raw_value
        if not raw_value:
            return datetime.utcnow().replace(tzinfo=timezone.utc)
        value = raw_value.strip()
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass

        for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
            try:
                dt = datetime.strptime(value, fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return datetime.utcnow().replace(tzinfo=timezone.utc)

    # Storage ------------------------------------------------------------- #
    def _persist_raw_payload(self, payload: Dict, case_number: str) -> Path:
        day_dir = self._raw_payload_dir / datetime.now(timezone.utc).strftime("%Y-%m-%d")
        day_dir.mkdir(parents=True, exist_ok=True)
        sanitized_case = re.sub(r"[^\w\-]+", "_", case_number)
        path = day_dir / f"{sanitized_case}.json"
        path.write_text(json.dumps(payload, indent=2))
        return path

    # Cost tracking ------------------------------------------------------- #
    def _track_costs(self, api_calls: int, records: int, billed_pages: int, billed_cost: float) -> None:
        if not self.cost_tracker or not CostEvent:
            return
        estimated_pages = max(1, api_calls) * float(self._cost_cfg.get("estimated_pages_per_case", 1))
        estimated_cost = estimated_pages * float(self._cost_cfg.get("per_page_usd", 0.1))
        pages = billed_pages or estimated_pages
        cost = billed_cost or estimated_cost
        event = CostEvent(
            service="pacer",
            action="case_locator_search",
            units=records,
            cost_usd=cost,
            metadata={
                "api_calls": str(api_calls),
                "billed_pages": f"{pages:.2f}",
                "estimated_pages": f"{estimated_pages:.2f}",
                "billed_cost": f"{billed_cost:.2f}",
            },
        )
        try:
            self.cost_tracker.record(event)
        except Exception as exc:  # pragma: no cover - defensive logging
            self.logger.warning("Failed to record PACER cost event: %s", exc)

    # Payload building ---------------------------------------------------- #
    def _build_search_payload(
        self,
        since: datetime,
        until: datetime,
        nos_codes: Iterable[str],
        limit: Optional[int],
    ) -> Dict:
        normalized_since = since
        if normalized_since.tzinfo is None:
            normalized_since = normalized_since.replace(tzinfo=timezone.utc)
        normalized_until = until if until.tzinfo else until.replace(tzinfo=timezone.utc)

        payload = {
            "dateFiledFrom": normalized_since.strftime("%Y-%m-%d"),
            "dateFiledTo": normalized_until.strftime("%Y-%m-%d"),
            "natureOfSuit": list(nos_codes) or self._defaults.get("nature_of_suit_codes", []),
        }

        page_size = int(self._defaults.get("page_size", 100))
        if limit and limit < page_size:
            payload["size"] = limit
        else:
            payload["size"] = page_size
        return payload

    def _extract_receipt_metrics(self, receipt: Optional[Dict]) -> tuple[int, float]:
        if not isinstance(receipt, dict):
            return 0, 0.0
        pages = receipt.get("billablePages") or receipt.get("pages")
        try:
            billed_pages = int(pages)
        except (TypeError, ValueError):
            billed_pages = 0
        fee_raw = receipt.get("searchFee") or receipt.get("totalFee") or receipt.get("amount")
        if isinstance(fee_raw, (int, float)):
            fee = float(fee_raw)
        elif isinstance(fee_raw, str):
            sanitized = fee_raw.replace("$", "").strip()
            fee = float(sanitized) if sanitized else 0.0
        else:
            fee = 0.0
        return billed_pages, fee

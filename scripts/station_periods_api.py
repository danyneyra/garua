"""Internal catalog maintenance only; not used by CLI/MCP downloads."""

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ENDPOINT = "https://servicios.senamhi.gob.pe/api/station/stations/{code}/periods"


def parse_periods(payload: object) -> list[str]:
    if not isinstance(payload, dict) or payload.get("status") is not True:
        raise ValueError("La API no confirmó una consulta exitosa")
    data = payload.get("data")
    if not isinstance(data, list):
        raise ValueError("data debe ser una lista de periodos")
    periods = set()
    for item in data:
        value = item.get("id") if isinstance(item, dict) else None
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{6}", value):
            raise ValueError(f"Periodo inválido: {value!r}")
        year, month = int(value[:4]), int(value[4:])
        if not 1 <= year <= 9999 or not 1 <= month <= 12:
            raise ValueError(f"Periodo fuera de rango: {value}")
        periods.add(f"{year:04d}-{month:02d}")
    return sorted(periods)


def create_session():
    session = requests.Session()
    retry = Retry(total=2, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("GET",), respect_retry_after_header=False)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def enrich_periods(candidate: dict, session) -> dict:
    """Keep evidence on failures and update the candidate only after validation."""
    url = ENDPOINT.format(code=quote(candidate["cod"], safe=""))
    evidence = {"url": url, "consultado_en": datetime.now(timezone.utc).isoformat()}
    try:
        response = session.get(url, timeout=(10, 30))
        evidence["http_status"] = response.status_code
        evidence["respuesta_texto"] = response.text
        response.raise_for_status()
        payload = response.json()
        evidence["respuesta"] = payload
        periods = parse_periods(payload)
        evidence.update(periodos=periods, primer_mes=periods[0] if periods else None,
                        ultimo_mes=periods[-1] if periods else None,
                        meses_anunciados=len(periods))
        candidate["data_since"] = periods[0] if periods else None
        candidate["availability_status"] = "periods_announced" if periods else "no_periods_announced"
        candidate["availability_checked_at"] = datetime.fromisoformat(evidence["consultado_en"]).astimezone(
            timezone(timedelta(hours=-5))).date().isoformat()
        evidence["revision"] = "candidata_incorporacion" if periods else "sin_periodos_anunciados"
    except (requests.RequestException, ValueError) as exc:
        evidence.update(revision="pendiente_consulta_periodos", error=str(exc))
    return evidence

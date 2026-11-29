"""Freeze availability batches and query one batch without changing the catalog."""

import argparse
import hashlib
import json
import random
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests
from compare_stations import ROOT, load_catalog
from station_periods_api import ENDPOINT, parse_periods

DIRECTORY = ROOT / "reports/availability-update"


def save(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def proposal(previous, periods):
    if not periods:
        return "empty_review", previous
    # Syntactically valid API values can still contain sentinel/erroneous years.
    # Preserve the complete response and require review instead of guessing a date.
    if any(period < "1900-01" for period in periods):
        return "dates_review", previous
    first = periods[0]
    if previous is None:
        return "initial_date", first
    if first < previous:
        return "expanded", first
    if first == previous:
        return "confirmed", previous
    return "shortened", first


def initialize():
    path = DIRECTORY / "plan.json"
    if path.exists():
        raise ValueError("El plan ya existe; no se reemplaza")
    source = ROOT / "src/garua/data/estaciones.json"
    snapshot = ROOT / "src/garua/data/s.json"
    additions = ROOT / "reports/api-additions-candidate.json"
    _, catalog = load_catalog(source)
    _, current = load_catalog(snapshot, api_format=True)
    added_codes = {x["cod"] for x in json.loads(additions.read_text(encoding="utf-8"))["candidatas"]}
    codes = sorted((catalog.keys() & current.keys()) - added_codes)
    assert len(codes) == 975, f"Se esperaban 975 estaciones: {len(codes)}"
    plan = {"version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
            "sources_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (source, snapshot, additions)},
            "stations": {code: catalog[code] for code in codes},
            "groups": [codes[i:i+50] for i in range(0, len(codes), 50)],
            "total": len(codes), "delay_seconds": [3, 6]}
    save(path, plan)
    print(f"Plan guardado: {len(plan['groups'])} grupos; {len(codes)} estaciones")


def run(group, limit, retry_pending):
    plan = json.loads((DIRECTORY / "plan.json").read_text(encoding="utf-8"))
    if not 1 <= group <= len(plan["groups"]) or (limit is not None and limit < 1):
        raise ValueError("Grupo o límite inválido")
    codes = plan["groups"][group-1]
    path = DIRECTORY / f"group-{group:02d}.json"
    plan_hash = hashlib.sha256((DIRECTORY / "plan.json").read_bytes()).hexdigest()
    report = {"group": group, "plan_sha256": plan_hash, "results": {}}
    if path.exists():
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("plan_sha256") != plan_hash:
            raise ValueError("El plan cambió; informe incompatible")
    attempted = 0
    # No automatic retries: all attempts receive an explicit randomized pause.
    with requests.Session() as session:
        for code in codes:
            existing = report["results"].get(code)
            if existing and (not retry_pending or existing["result"] != "pending"):
                continue
            delay = random.uniform(3, 6)
            if existing:
                delay += 30
            time.sleep(delay)
            station = plan["stations"][code]
            entry = {"code": code, "name": station["nom"], "previous": station.get("data_since"),
                     "queried_at": datetime.now(timezone.utc).isoformat(), "delay_seconds": delay,
                     "url": ENDPOINT.format(code=quote(code, safe="")), "result": "pending"}
            stop = False
            try:
                response = session.get(entry["url"], timeout=(10, 30))
                entry.update(http_status=response.status_code, response_text=response.text)
                if response.status_code in (403, 429):
                    stop = True
                    entry["retry_after"] = response.headers.get("Retry-After")
                    entry["error"] = "Acceso restringido; detener y respetar Retry-After antes de reanudar"
                else:
                    payload = response.json()
                    entry["response"] = payload
                    if (response.status_code in (200, 422) and isinstance(payload, dict)
                            and payload.get("status") is False and payload.get("data") is None
                            and payload.get("message") == "La estación está desactivada y no publica datos"):
                        entry["result"] = "deactivated_review"
                    else:
                        response.raise_for_status()
                        periods = parse_periods(payload)
                        result, proposed = proposal(entry["previous"], periods)
                        entry.update(result=result, proposed=proposed, periods=periods,
                                     first=periods[0] if periods else None,
                                     last=periods[-1] if periods else None, count=len(periods))
            except (requests.RequestException, ValueError) as exc:
                entry["error"] = str(exc)
            if existing:
                entry["previous_attempts"] = existing.get("previous_attempts", []) + [
                    {k: v for k, v in existing.items() if k != "previous_attempts"}]
            report["results"][code] = entry
            report.update(remaining=len(codes)-len(report["results"]),
                          summary=dict(Counter(x["result"] for x in report["results"].values())))
            save(path, report)
            attempted += 1
            print(f"Grupo {group}: {code} {entry['result']} ({entry['previous']} -> {entry.get('proposed')})", flush=True)
            if stop or (limit is not None and attempted >= limit):
                break
    print(json.dumps(report.get("summary", {})))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--group", type=int)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--retry-pending", action="store_true")
    args = parser.parse_args()
    try:
        if args.init:
            if args.group is not None:
                raise ValueError("Inicializar y consultar son pasos separados")
            initialize()
        elif args.group is not None:
            run(args.group, args.limit, args.retry_pending)
        else:
            parser.error("Usar --init o --group NUMERO")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"Error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Prepare a resumable classification of absent stations; never edit the catalog."""

import argparse
import hashlib
import json
import math
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import requests
from compare_stations import ROOT, load_catalog
from station_periods_api import ENDPOINT, parse_periods

sys.path.insert(0, str(ROOT / "src"))
from garua.models.station import Station

DISABLED = "La estación está desactivada y no publica datos"


def classify(payload):
    if (isinstance(payload, dict) and payload.get("status") is False
            and payload.get("message") == DISABLED and payload.get("data") is None):
        return "deactivated", None
    periods = parse_periods(payload)
    return ("historical" if periods else "absent"), periods


def prepare_candidate(original, payload, stamp):
    status, periods = classify(payload)
    candidate = dict(original)
    candidate.update(catalog_status=status, catalog_checked_at=stamp.astimezone(timezone(timedelta(hours=-5))).date().isoformat())
    if periods is not None:
        candidate.update(availability_status="periods_announced" if periods else "no_periods_announced",
                         availability_checked_at=candidate["catalog_checked_at"])
    candidate["note"] = {"historical": "Estación fuera del catálogo vigente; solo publica información histórica y no recibe nuevos datos.",
                         "deactivated": "SENAMHI informa que la estación está desactivada y no publica datos. Se conserva para identificar archivos históricos.",
                         "absent": "Fuera del catálogo vigente y sin periodos anunciados; baja no confirmada."}[status]
    Station(**candidate)
    return {"resultado": status, "periodos": periods, "candidata": candidate}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", type=Path, default=ROOT / "src/garua/data/estaciones.json")
    parser.add_argument("--current", type=Path, default=ROOT / "src/garua/data/s.json")
    parser.add_argument("--output", type=Path, default=ROOT / "reports/absent-api-classification.json")
    parser.add_argument("--delay", type=float, default=3.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--reprocess", action="store_true", help="Reclasificar respuestas guardadas sin consultar la red; requiere --resume")
    args = parser.parse_args()
    try:
        if not math.isfinite(args.delay) or args.delay < 3:
            raise ValueError("La pausa mínima es de 3 segundos")
        if args.reprocess and (not args.resume or not args.output.exists()):
            raise ValueError("--reprocess requiere --resume y un informe existente")
        sources = [args.published.resolve(), args.current.resolve()]
        output = args.output.resolve()
        temporary = output.with_name(output.name + ".tmp")
        for destination in (output, temporary):
            if any(destination == p or (destination.exists() and destination.samefile(p)) for p in sources):
                raise ValueError("No se puede sobrescribir una fuente")
        hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
        _, published = load_catalog(sources[0])
        _, current = load_catalog(sources[1], api_format=True)
        codes = sorted(published.keys() - current.keys())
        report = {"version": 1, "fuentes_sha256": hashes, "estaciones": [], "total": len(codes)}
        if args.resume and output.exists():
            report = json.loads(output.read_text(encoding="utf-8"))
            if report.get("version") != 1 or report.get("fuentes_sha256") != hashes:
                raise ValueError("Las fuentes cambiaron; no se puede reanudar")
        results = {item["cod"]: item for item in report["estaciones"]}

        def save():
            if hashes != {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}:
                raise ValueError("Las fuentes cambiaron durante la consulta")
            report.update(estaciones=list(results.values()), pendientes=len(codes) - len(results),
                          resumen=dict(Counter(x["resultado"] for x in results.values())))
            output.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(output)

        if args.reprocess:
            for code, entry in results.items():
                try:
                    if entry.get("http_status") not in (200, 422):
                        continue
                    payload = json.loads(entry["respuesta_texto"])
                    if entry["http_status"] == 422 and classify(payload)[0] != "deactivated":
                        continue
                    entry.update(prepare_candidate(published[code], payload, datetime.fromisoformat(entry["consultado_en"])))
                    entry["respuesta"] = payload
                    entry.pop("error", None)
                except (ValueError, KeyError, TypeError):
                    continue
            save()
            print(json.dumps(report["resumen"]))
            return 1 if report["pendientes"] or report["resumen"].get("pending") else 0

        with requests.Session() as session:
            for code in codes:
                if code in results and results[code]["resultado"] != "pending":
                    continue
                time.sleep(args.delay)
                stamp = datetime.now(timezone.utc)
                entry = {"cod": code, "nom": published[code]["nom"], "resultado": "pending",
                         "consultado_en": stamp.isoformat(), "url": ENDPOINT.format(code=quote(code, safe=""))}
                stop = False
                try:
                    response = session.get(entry["url"], timeout=(10, 30))
                    entry.update(http_status=response.status_code, respuesta_texto=response.text)
                    stop = response.status_code in (403, 429)
                    if response.status_code != 422:
                        response.raise_for_status()
                    payload = response.json()
                    entry["respuesta"] = payload
                    if response.status_code == 422 and not (
                        isinstance(payload, dict) and payload.get("status") is False
                        and payload.get("message") == DISABLED and payload.get("data") is None
                    ):
                        response.raise_for_status()
                    entry.update(prepare_candidate(published[code], payload, stamp))
                except (requests.RequestException, ValueError) as exc:
                    entry["error"] = str(exc)
                results[code] = entry
                save()
                print(f"{len(results)}/{len(codes)} {code}: {entry['resultado']}", flush=True)
                if stop:
                    print("Consulta detenida por HTTP 403/429; reanudar más tarde.", flush=True)
                    break
        save()
        print(json.dumps(report["resumen"]))
        return 1 if report["pendientes"] or report["resumen"].get("pending") else 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

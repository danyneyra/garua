"""Prepare new stations locally from the portal snapshot, without network calls."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

from compare_stations import ROOT, load_catalog
from station_periods_api import create_session, enrich_periods

sys.path.insert(0, str(ROOT / "src"))
from garua.models.station import Station


def resolve_location(record: dict, locations: dict) -> dict:
    parts = []
    for field in ("departmentId", "provinceId", "districtId"):
        value = record.get(field)
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError(f"{field} inválido")
        value = str(value)
        if not value.isascii() or not value.isdigit() or not 1 <= len(value) <= 2:
            raise ValueError(f"{field} inválido")
        parts.append(value.zfill(2))
    code = "".join(parts)
    if code not in locations:
        raise ValueError(f"Ubigeo sin coincidencia: {code}")
    location = locations[code]
    return {target: location[source].upper() for target, source in
            (("dep", "department"), ("prov", "province"), ("dist", "district"))}


def prepare_additions(published: dict, current: dict, raw: list, locations: dict):
    originals = {item["stationId"].strip().upper(): item for item in raw}
    candidates, review = [], []
    for code in sorted(current.keys() - published.keys()):
        record = dict(current[code])
        entry = {"cod": code, "typeId_original": originals[code]["typeId"]}
        try:
            record.update(resolve_location(originals[code], locations))
            record["data_since"] = None
            Station(**record)
            candidates.append(record)
            entry["revision"] = "pendiente_consulta_periodos"
        except (ValueError, KeyError, TypeError) as exc:
            entry.update(revision="pendiente_metadatos", error=str(exc))
        review.append(entry)
    return candidates, review


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", type=Path, default=ROOT / "src/garua/data/estaciones.json")
    parser.add_argument("--current", type=Path, default=ROOT / "src/garua/data/s.json")
    parser.add_argument("--ubigeos", type=Path, default=ROOT / "src/garua/data/ubigeos.json")
    parser.add_argument("--output", type=Path, default=ROOT / "reports/api-additions-candidate.json")
    parser.add_argument("--fetch-periods", action="store_true", help="Consultar la API interna de periodos para las altas")
    args = parser.parse_args()
    try:
        inputs = [p.resolve() for p in (args.published, args.current, args.ubigeos)]
        output = args.output.resolve()
        if any(output == p or (output.exists() and output.samefile(p)) for p in inputs):
            raise ValueError("El informe no puede sobrescribir una fuente")
        content = {p: p.read_bytes() for p in inputs}
        _, published = load_catalog(inputs[0])
        _, current = load_catalog(inputs[1], api_format=True)
        raw = json.loads(content[inputs[1]].decode("utf-8-sig"))
        locations = {}
        for item in json.loads(content[inputs[2]].decode("utf-8-sig")):
            code = item["ubigeo"]
            if code in locations:
                raise ValueError(f"Ubigeo duplicado: {code}")
            locations[code] = item
        candidates, review = prepare_additions(published, current, raw, locations)
        if args.fetch_periods:
            entries = {entry["cod"]: entry for entry in review}
            with create_session() as session:
                for index, candidate in enumerate(candidates):
                    if index:
                        time.sleep(0.5)
                    evidence = enrich_periods(candidate, session)
                    entries[candidate["cod"]].update(revision=evidence["revision"], consulta_periodos=evidence)
                    Station(**candidate)
                    print(f"{candidate['cod']}: {evidence['revision']}; data_since={candidate['data_since']}", flush=True)
        report = {
            "fuentes_sha256": {str(p): hashlib.sha256(body).hexdigest() for p, body in content.items()},
            "candidatas": candidates, "revision": review,
            "criterio": "Solo altas; catálogo publicado intacto. Periodos anunciados no garantizan observaciones. Revisar consulta_periodos antes de incorporar.",
        }
        if any(p.read_bytes() != body for p, body in content.items()):
            raise ValueError("Las fuentes cambiaron durante la preparación")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Candidatas: {len(candidates)}; pendientes de metadatos: {len(review) - len(candidates)}. {output}")
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

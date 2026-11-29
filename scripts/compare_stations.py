"""Compare the published catalog against a local SENAMHI snapshot, read-only.

Run from any directory: python scripts/compare_stations.py
Exit codes: 0 = valid comparison (including differences), 1 = invalid input/output.
"""

from __future__ import annotations

import argparse
import json
import sys
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("nom", "cate", "ico", "estado", "lat", "lon")


def load_catalog(path: Path, *, api_format: bool = False) -> tuple[list[dict], dict[str, dict]]:
    """Reject ambiguous identities instead of silently overwriting duplicates."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, list):
        raise ValueError(f"{path}: se esperaba una lista JSON")
    if api_format:
        data = [adapt_api_station(record) for record in data]
    indexed = {}
    errors = []
    for position, record in enumerate(data, start=1):
        if not isinstance(record, dict):
            errors.append(f"fila {position}: se esperaba un objeto")
            continue
        code = record.get("cod")
        if not isinstance(code, str) or not code.strip():
            errors.append(f"fila {position}: cod debe ser texto no vacío")
            continue
        code = code.strip().upper()
        if code in indexed:
            errors.append(f"fila {position}: código duplicado {code}")
        else:
            indexed[code] = record
        for field in ("nom", "cate", "ico"):
            value = record.get(field)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"fila {position} ({code}): {field} debe ser texto no vacío")
    if errors:
        raise ValueError(f"{path}:\n" + "\n".join(errors))
    return data, indexed


def adapt_api_station(record: object) -> dict:
    """Adapt the new portal snapshot in memory; never infer enriched metadata."""
    if not isinstance(record, dict):
        raise ValueError("Se esperaba un objeto de estación de la API")
    adapted = {
        target: record.get(source)
        for target, source in {
            "cod": "stationId", "cod_old": "legacyStationId", "nom": "name",
            "cate": "categoryAbbreviation", "ico": "typeId",
        }.items()
    }
    if adapted["ico"] in ("M1", "M2"):
        adapted["ico"] = "M"
    adapted["cod_ui"] = record.get("stationId")
    statuses = {1: "REAL", 2: "DIFERIDO", 3: "AUTOMATICA"}
    if "receptionTypeId" in record:
        reception = record["receptionTypeId"]
        if type(reception) is not int or reception not in statuses:
            raise ValueError(f"{adapted['cod']}: receptionTypeId desconocido")
        adapted["estado"] = statuses[reception]
    if "altitude" in record:
        adapted["alt"] = record["altitude"]
    for target, source in (("lat", "latitude"), ("lon", "longitude")):
        value = record.get(source)
        if value is not None:
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{adapted['cod']}: {source} inválida") from None
            limit = 90 if target == "lat" else 180
            if isinstance(value, bool) or not math.isfinite(number) or abs(number) > limit:
                raise ValueError(f"{adapted['cod']}: {source} fuera de rango")
            adapted[target] = number
    return adapted


def normalized(value: object) -> object:
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    return value


def compare(published: dict[str, dict], current: dict[str, dict]) -> dict:
    shared = published.keys() & current.keys()
    changed = []
    for code in sorted(shared):
        before, after = published[code], current[code]
        changes = {
            field: {"publicado": before[field], "actual": after[field]}
            for field in FIELDS
            if field in before
            and field in after
            and normalized(before[field]) != normalized(after[field])
        }
        if changes:
            changed.append({"cod": code, "nom": after["nom"], "campos": changes})
    added = [current[code] for code in sorted(current.keys() - published.keys())]
    absent = [published[code] for code in sorted(published.keys() - current.keys())]
    return {
        "resumen": {
            "publicadas": len(published),
            "actuales": len(current),
            "comunes": len(shared),
            "agregadas": len(added),
            "ausentes": len(absent),
            "con_cambios": len(changed),
            "sin_cambios_en_campos_comparados": len(shared) - len(changed),
        },
        "agregadas": added,
        "ausentes": absent,
        "cambios": changed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", type=Path, default=ROOT / "src/garua/data/estaciones.json")
    parser.add_argument("--current", type=Path, default=ROOT / "src/garua/data/s.json")
    parser.add_argument("--current-format", choices=("api", "catalog"), default="api",
                        help="api: nuevo portal; catalog: formato anterior cod/nom/cate/ico")
    parser.add_argument("--output", type=Path, help="Guardar informe JSON; nunca una fuente")
    args = parser.parse_args()
    try:
        sources = (args.published.resolve(), args.current.resolve())
        if sources[0] == sources[1] or sources[0].samefile(sources[1]):
            raise ValueError("Las fuentes deben ser archivos diferentes")
        if args.output:
            output = args.output.resolve()
            if output in sources or (
                output.exists() and any(output.samefile(source) for source in sources)
            ):
                raise ValueError("El informe no puede sobrescribir una fuente")
        _, published = load_catalog(args.published)
        _, current = load_catalog(args.current, api_format=args.current_format == "api")
        report = compare(published, current)
        report["fuentes"] = {"publicada": str(sources[0]), "actual": str(sources[1])}
        report["formato_actual"] = args.current_format
        for key, value in report["resumen"].items():
            print(f"{key}: {value}")
        for key, title in (("agregadas", "Agregadas"), ("ausentes", "Ausentes del listado actual")):
            print(f"\n{title}:")
            for record in report[key]:
                print(f"  {record['cod']} | {record['nom']} | {record['cate']} | {record['ico']}")
        print("\nCambios en estaciones comunes:")
        for record in report["cambios"]:
            print(f"  {record['cod']} | {record['nom']}")
            for field, values in record["campos"].items():
                print(f"    {field}: {values['publicado']!r} -> {values['actual']!r}")
        print("\nAusente no implica descontinuada: requiere verificación posterior.")
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

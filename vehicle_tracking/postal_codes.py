"""Postal code lookup for Singapore booking forms."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional


class PostalCodeLookupError(LookupError):
    """Raised when a postal code cannot be resolved."""


@dataclass
class PostalCodeRecord:
    """Resolved postal code details."""

    postal_code: str
    place_name: str
    latitude: float
    longitude: float

    def to_dict(self) -> Dict[str, object]:
        return {
            "postal_code": self.postal_code,
            "place_name": self.place_name,
            "latitude": self.latitude,
            "longitude": self.longitude,
        }


class PostalCodeDirectory:
    """In-memory postal code directory loaded from CSV or GeoJSON."""

    def __init__(self, data_path: str) -> None:
        self.data_path = Path(data_path)
        self._records = self._load()

    def lookup(self, postal_code: str) -> PostalCodeRecord:
        normalized = postal_code.strip()
        record = self._records.get(normalized)
        if record is None:
            raise PostalCodeLookupError(f"postal code {normalized} was not found")
        return record

    def _load(self) -> Dict[str, PostalCodeRecord]:
        if self._looks_like_geojson():
            return self._load_geojson()
        return self._load_csv()

    def _load_csv(self) -> Dict[str, PostalCodeRecord]:
        records: Dict[str, PostalCodeRecord] = {}
        with self.data_path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                postal_code = self._extract_csv_postal_code(row)
                if not postal_code:
                    continue
                try:
                    record = PostalCodeRecord(
                        postal_code=postal_code,
                        place_name=(
                            (row.get("building_name") or "").strip()
                            or (row.get("place_name") or "").strip()
                            or (row.get("address") or "").strip()
                        ),
                        latitude=float(row["latitude"]),
                        longitude=float(row["longitude"]),
                    )
                except (KeyError, TypeError, ValueError):
                    continue
                records[postal_code] = record
        return records

    def _load_geojson(self) -> Dict[str, PostalCodeRecord]:
        records: Dict[str, PostalCodeRecord] = {}
        with self.data_path.open(encoding="utf-8") as handle:
            data = json.load(handle)
        for feature in data.get("features", []):
            properties = feature.get("properties", {})
            geometry = feature.get("geometry", {})
            coordinates = geometry.get("coordinates", [])
            postal_code = str(properties.get("POSTALCODE", "")).strip()
            if not postal_code or len(coordinates) < 2:
                continue
            try:
                longitude = float(coordinates[0])
                latitude = float(coordinates[1])
            except (TypeError, ValueError):
                continue
            records[postal_code] = PostalCodeRecord(
                postal_code=postal_code,
                place_name=str(
                    properties.get("VENUE_NAME")
                    or properties.get("STREETNAME")
                    or properties.get("BLK_NO")
                    or postal_code
                ).strip(),
                latitude=latitude,
                longitude=longitude,
            )
        return records

    def _looks_like_geojson(self) -> bool:
        with self.data_path.open(encoding="utf-8") as handle:
            start = handle.read(64).lstrip()
        return start.startswith("{")

    @staticmethod
    def _extract_csv_postal_code(row: Dict[str, str]) -> str:
        postal_code = (row.get("postal_code") or "").strip()
        if postal_code.isdigit() and len(postal_code) == 6:
            return postal_code
        address = (row.get("address") or "").strip()
        match = re.search(r"(\d{6})\s*$", address)
        if match:
            return match.group(1)
        return ""


class FakePostalCodeDirectory:
    """Test double for postal code lookup."""

    def __init__(self) -> None:
        self.records = {
            "018906": PostalCodeRecord(
                postal_code="018906",
                place_name="SINGAPORE CHINESE CULTURAL CENTRE",
                latitude=1.275804635,
                longitude=103.849615,
            ),
            "018916": PostalCodeRecord(
                postal_code="018916",
                place_name="CENTRAL BOULEVARD TOWERS",
                latitude=1.27974389,
                longitude=103.8515913,
            ),
        }

    def lookup(self, postal_code: str) -> PostalCodeRecord:
        record = self.records.get(postal_code.strip())
        if record is None:
            raise PostalCodeLookupError(f"postal code {postal_code.strip()} was not found")
        return record

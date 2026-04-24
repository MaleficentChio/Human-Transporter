"""Grab Maps integration helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Protocol, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from vehicle_tracking.config import AppConfig


class GrabMapsError(RuntimeError):
    """Raised when Grab Maps integration fails."""


class GrabMapsGateway(Protocol):
    """Protocol for Grab Maps integrations."""

    def get_style(self) -> Dict[str, object]:
        ...

    def proxy_path(self, raw_path: str) -> Tuple[bytes, str]:
        ...

    def get_route(
        self, coordinates: List[Dict[str, float]], profile: str = "driving"
    ) -> Dict[str, object]:
        ...

    def get_status(self) -> Dict[str, object]:
        ...


@dataclass
class HTTPResult:
    """Simple HTTP result wrapper."""

    body: bytes
    content_type: str


class GrabMapsClient:
    """Grab Maps integration using the API key for style, tiles, and routing."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def get_style(self) -> Dict[str, object]:
        """Fetch and rewrite the Grab style JSON for local proxy use."""
        if not self.config.grab_maps_api_key:
            raise GrabMapsError("Grab Maps API key is not configured")

        request = Request(
            f"{self.config.grab_maps_base_url}/api/style.json",
            headers={"Authorization": f"Bearer {self.config.grab_maps_api_key}"},
        )
        result = self._perform_http(request)
        import json
        style = json.loads(result.body.decode("utf-8"))
        self._validate_core_assets()
        return self._rewrite_style(style)

    def proxy_path(self, raw_path: str) -> Tuple[bytes, str]:
        """Proxy Grab assets like tiles, glyphs, and sprites."""
        if not self.config.grab_maps_api_key:
            raise GrabMapsError("Grab Maps API key is not configured")

        normalized_path = raw_path.lstrip("/")
        request = Request(
            f"{self.config.grab_maps_base_url}/{normalized_path}",
            headers={"Authorization": f"Bearer {self.config.grab_maps_api_key}"},
        )
        result = self._perform_http(request)
        return result.body, result.content_type

    def get_route(
        self, coordinates: List[Dict[str, float]], profile: str = "driving"
    ) -> Dict[str, object]:
        """Calculate a route using Grab Maps directions."""
        if not self.config.grab_maps_api_key:
            raise GrabMapsError("Grab Maps API key is not configured")
        if len(coordinates) < 2:
            raise GrabMapsError("At least two coordinates are required")

        query_items = []
        for coordinate in coordinates:
            query_items.append(
                ("coordinates", f"{coordinate['longitude']},{coordinate['latitude']}")
            )
        query_items.extend(
            [
                ("profile", profile),
                ("overview", "full"),
                ("geometries", "polyline"),
                ("steps", "true"),
            ]
        )
        request = Request(
            f"{self.config.grab_maps_base_url}/api/v1/maps/eta/v1/direction?{urlencode(query_items)}",
            headers={"Authorization": f"Bearer {self.config.grab_maps_api_key}"},
        )
        result = self._perform_http(request)
        import json
        payload = json.loads(result.body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise GrabMapsError("Unexpected Grab Maps directions response")
        return payload

    def get_status(self) -> Dict[str, object]:
        """Check whether Grab style access is currently healthy."""
        if not self.config.grab_maps_api_key:
            return {"provider": "grab_maps", "status": "not_configured"}

        try:
            self.get_style()
            return {"provider": "grab_maps", "status": "ok"}
        except GrabMapsError as exc:
            return {
                "provider": "grab_maps",
                "status": "fallback",
                "message": "Grab Maps basemap is temporarily unavailable; using fallback map.",
                "technical_detail": str(exc),
            }

    def _validate_core_assets(self) -> None:
        """Ensure the core tile asset used by the basemap is reachable."""
        tile_request = Request(
            f"{self.config.grab_maps_base_url}/maps/tiles/v2/vector/karta-v3/11/1649/964.pbf",
            headers={"Authorization": f"Bearer {self.config.grab_maps_api_key}"},
        )
        self._perform_http(tile_request)

    def _perform_http(self, request: Request) -> HTTPResult:
        try:
            with urlopen(request, timeout=15) as response:
                body = response.read()
                headers = dict(response.headers.items())
                content_type = headers.get("Content-Type", "application/octet-stream")
                result = HTTPResult(body=body, content_type=content_type)
                return result
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise GrabMapsError(f"Grab Maps request failed: {exc.code} {body}") from exc
        except URLError as exc:
            raise GrabMapsError(f"Grab Maps request failed: {exc.reason}") from exc

    def _rewrite_style(self, style: Dict[str, object]) -> Dict[str, object]:
        return self._rewrite_value(style)

    def _rewrite_value(self, value):  # type: ignore[no-untyped-def]
        if isinstance(value, dict):
            return {key: self._rewrite_value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._rewrite_value(item) for item in value]
        if isinstance(value, str) and value.startswith(self.config.grab_maps_base_url + "/"):
            parsed = urlparse(value)
            path = parsed.path.lstrip("/")
            if parsed.query:
                path = f"{path}?{parsed.query}"
            return f"/grab/raw/{path}"
        return value


class FakeGrabMapsClient:
    """Test double for Grab Maps integration."""

    def get_style(self) -> Dict[str, object]:
        return {
            "version": 8,
            "sources": {},
            "layers": [],
            "sprite": "/grab/raw/api/maps/tiles/v2/styles/urban-light/sprite",
            "glyphs": "/grab/raw/api/maps/tiles/v2/fonts/{fontstack}/{range}.pbf",
        }

    def proxy_path(self, raw_path: str) -> Tuple[bytes, str]:
        return f"proxied:{raw_path}".encode("utf-8"), "text/plain; charset=utf-8"

    def get_route(
        self, coordinates: List[Dict[str, float]], profile: str = "driving"
    ) -> Dict[str, object]:
        return {
            "code": "ok",
            "routes": [
                {
                    "distance": 4200,
                    "duration": 780,
                    "geometry": "encoded_polyline",
                    "legs": [],
                    "profile": profile,
                    "coordinates": coordinates,
                }
            ],
        }

    def get_status(self) -> Dict[str, object]:
        return {"provider": "grab_maps", "status": "ok"}


def vehicle_type_to_grab_profile(vehicle_type: str) -> str:
    """Map app vehicle types to Grab route profiles."""
    mapping = {
        "car": "driving",
        "motorcycle": "motorcycle",
        "bicycle": "cycling",
    }
    return mapping.get(vehicle_type, "driving")


def fallback_style() -> Dict[str, object]:
    """Return a simple fallback basemap style when Grab assets are unavailable."""
    return {
        "version": 8,
        "name": "fallback-osm-raster",
        "sources": {
            "osm": {
                "type": "raster",
                "tiles": [
                    "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                ],
                "tileSize": 256,
                "attribution": "© OpenStreetMap contributors",
            }
        },
        "layers": [
            {
                "id": "osm-raster",
                "type": "raster",
                "source": "osm",
                "minzoom": 0,
                "maxzoom": 19,
            }
        ],
        "center": [103.8198, 1.3521],
        "zoom": 11,
        "metadata": {
            "fallback": True,
            "message": "Grab Maps basemap temporarily unavailable; using fallback raster style.",
        },
    }

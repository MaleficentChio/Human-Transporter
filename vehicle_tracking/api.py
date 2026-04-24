"""Minimal JSON API for the vehicle tracking MVP."""

from __future__ import annotations

import json
from http import HTTPStatus
from pathlib import Path
from typing import Dict, Optional, Tuple
from wsgiref.simple_server import make_server

from vehicle_tracking.config import AppConfig, load_config
from vehicle_tracking.grab import (
    FakeGrabMapsClient,
    GrabMapsClient,
    GrabMapsError,
    GrabMapsGateway,
    fallback_style,
    vehicle_type_to_grab_profile,
)
from vehicle_tracking.models import User, UserRole
from vehicle_tracking.postal_codes import (
    FakePostalCodeDirectory,
    PostalCodeDirectory,
    PostalCodeLookupError,
)
from vehicle_tracking.services import (
    AuthenticationError,
    AuthorizationError,
    DispatchError,
    NotFoundError,
    ValidationError,
    VehicleTrackingService,
)
from vehicle_tracking.store import Store, build_default_store


class VehicleTrackingAPI:
    """A tiny WSGI app that exposes the MVP service."""

    def __init__(
        self,
        service: Optional[VehicleTrackingService] = None,
        grab_client: Optional[GrabMapsGateway] = None,
        config: Optional[AppConfig] = None,
        postal_codes: Optional[PostalCodeDirectory] = None,
    ) -> None:
        self.config = config or load_config()
        self.service = service or VehicleTrackingService(
            build_default_store(self.config.database_path)
        )
        self.grab_client = grab_client or GrabMapsClient(self.config)
        self.postal_codes = postal_codes or PostalCodeDirectory(self.config.postal_code_data_path)

    def __call__(self, environ, start_response):  # type: ignore[no-untyped-def]
        method = environ["REQUEST_METHOD"]
        path = environ["PATH_INFO"]

        try:
            if method == "GET" and path == "/app/commander":
                return self._serve_static("commander.html", start_response)
            if method == "GET" and path == "/app/driver":
                return self._serve_static("driver.html", start_response)
            if method == "GET" and path == "/app/user":
                return self._serve_static("user.html", start_response)
            if method == "GET" and path == "/grab/style.json":
                try:
                    return self._serve_json_payload(
                        self.grab_client.get_style(), start_response
                    )
                except GrabMapsError:
                    return self._serve_json_payload(fallback_style(), start_response)
            if method == "GET" and path.startswith("/grab/raw/"):
                return self._serve_grab_proxy(path, start_response)

            payload = self._read_json(environ)
            current_user = self._authenticate_request(environ, method, path)
            status_code, body = self._route(method, path, payload, current_user)
        except ValidationError as exc:
            status_code, body = HTTPStatus.BAD_REQUEST, {"error": str(exc)}
        except AuthenticationError as exc:
            status_code, body = HTTPStatus.UNAUTHORIZED, {"error": str(exc)}
        except AuthorizationError as exc:
            status_code, body = HTTPStatus.FORBIDDEN, {"error": str(exc)}
        except NotFoundError as exc:
            status_code, body = HTTPStatus.NOT_FOUND, {"error": str(exc)}
        except DispatchError as exc:
            status_code, body = HTTPStatus.CONFLICT, {"error": str(exc)}
        except GrabMapsError as exc:
            status_code, body = HTTPStatus.BAD_GATEWAY, {"error": str(exc)}
        except PostalCodeLookupError as exc:
            status_code, body = HTTPStatus.NOT_FOUND, {"error": str(exc)}
        except json.JSONDecodeError:
            status_code, body = HTTPStatus.BAD_REQUEST, {"error": "invalid JSON body"}
        except Exception as exc:  # pragma: no cover
            status_code, body = HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)}

        response = json.dumps(body).encode("utf-8")
        start_response(
            f"{status_code.value} {status_code.phrase}",
            [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(response))),
            ],
        )
        return [response]

    def _route(
        self, method: str, path: str, payload: Dict[str, object], current_user: Optional[User]
    ) -> Tuple[HTTPStatus, Dict[str, object]]:
        parts = [part for part in path.split("/") if part]

        if method == "GET" and path == "/health":
            return HTTPStatus.OK, {"status": "ok"}

        if method == "GET" and len(parts) == 2 and parts[0] == "postal-codes":
            return HTTPStatus.OK, self.postal_codes.lookup(parts[1]).to_dict()

        if method == "POST" and path == "/auth/register":
            return HTTPStatus.CREATED, self.service.register_user(payload)

        if method == "POST" and path == "/auth/login":
            return HTTPStatus.OK, self.service.login_user(payload)

        if method == "POST" and path == "/seed":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.CREATED, self.service.seed_demo_data()

        if method == "GET" and path == "/vehicles":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, {"items": self.service.list_vehicles()}

        if method == "POST" and path == "/vehicles":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.CREATED, self.service.create_vehicle(payload)

        if method == "GET" and path == "/drivers":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, {"items": self.service.list_drivers()}

        if method == "POST" and path == "/drivers":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.CREATED, self.service.create_driver(payload)

        if method == "POST" and len(parts) == 3 and parts[0] == "drivers" and parts[2] == "availability":
            self._require_roles(current_user, [UserRole.DRIVER, UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, self.service.set_driver_availability(parts[1], payload)

        if method == "POST" and len(parts) == 3 and parts[0] == "drivers" and parts[2] == "location":
            self._require_roles(current_user, [UserRole.DRIVER, UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, self.service.update_driver_location(parts[1], payload)

        if method == "POST" and path == "/bookings":
            self._require_roles(current_user, [UserRole.VEHICLE_USER, UserRole.FLEET_COMMANDER])
            if current_user and current_user.role == UserRole.VEHICLE_USER:
                return HTTPStatus.CREATED, self.service.create_user_booking(current_user, payload)
            return HTTPStatus.CREATED, self.service.create_booking(payload)

        if method == "GET" and path == "/bookings":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, {"items": self.service.list_bookings()}

        if method == "GET" and len(parts) == 2 and parts[0] == "bookings":
            self._require_roles(
                current_user,
                [UserRole.VEHICLE_USER, UserRole.FLEET_COMMANDER, UserRole.DRIVER],
            )
            return HTTPStatus.OK, self.service.get_booking(parts[1])

        if method == "GET" and len(parts) == 3 and parts[0] == "bookings" and parts[2] == "candidates":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, {"items": self.service.list_booking_dispatch_candidates(parts[1])}

        if method == "POST" and len(parts) == 3 and parts[0] == "bookings" and parts[2] == "reassign":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, self.service.reassign_booking(parts[1], payload)

        if method == "POST" and len(parts) == 3 and parts[0] == "bookings" and parts[2] == "cancel":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, self.service.cancel_booking(parts[1])

        if method == "GET" and path == "/dashboard/summary":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, self.service.dashboard_summary()

        if method == "GET" and path == "/dashboard/live-map":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, {"items": self.service.live_map_snapshot()}

        if method == "GET" and path == "/alerts":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, {"items": self.service.list_alerts()}

        if method == "POST" and len(parts) == 3 and parts[0] == "alerts" and parts[2] == "resolve":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, self.service.resolve_alert(parts[1])

        if method == "GET" and path == "/user/me":
            self._require_roles(current_user, [UserRole.VEHICLE_USER])
            return HTTPStatus.OK, self.service.get_user_home(current_user)

        if method == "GET" and path == "/user/me/bookings":
            self._require_roles(current_user, [UserRole.VEHICLE_USER])
            return HTTPStatus.OK, {"items": self.service.list_user_bookings(current_user)}

        if method == "POST" and path == "/user/me/bookings":
            self._require_roles(current_user, [UserRole.VEHICLE_USER])
            return HTTPStatus.CREATED, self.service.create_user_booking(current_user, payload)

        if method == "POST" and len(parts) == 5 and parts[0] == "user" and parts[1] == "me" and parts[2] == "bookings" and parts[4] == "cancel":
            self._require_roles(current_user, [UserRole.VEHICLE_USER])
            return HTTPStatus.OK, self.service.cancel_user_booking(current_user, parts[3])

        if method == "GET" and path == "/driver/me":
            self._require_roles(current_user, [UserRole.DRIVER])
            return HTTPStatus.OK, self.service.get_driver_home(current_user)

        if method == "POST" and path == "/driver/me/availability":
            self._require_roles(current_user, [UserRole.DRIVER])
            return HTTPStatus.OK, self.service.set_authenticated_driver_availability(
                current_user, payload
            )

        if method == "POST" and path == "/driver/me/location":
            self._require_roles(current_user, [UserRole.DRIVER])
            return HTTPStatus.OK, self.service.update_authenticated_driver_location(
                current_user, payload
            )

        if method == "POST" and path == "/driver/me/trip/status":
            self._require_roles(current_user, [UserRole.DRIVER])
            return HTTPStatus.OK, self.service.update_authenticated_driver_trip_status(
                current_user, payload
            )

        if method == "POST" and path == "/driver/me/issue":
            self._require_roles(current_user, [UserRole.DRIVER])
            return HTTPStatus.CREATED, self.service.report_authenticated_driver_issue(
                current_user, payload
            )

        if method == "GET" and path == "/grab/status":
            self._require_roles(current_user, [UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, self.grab_client.get_status()

        if method == "GET" and len(parts) == 4 and parts[0] == "grab" and parts[1] == "bookings" and parts[3] == "route":
            self._require_roles(
                current_user,
                [UserRole.FLEET_COMMANDER, UserRole.VEHICLE_USER, UserRole.DRIVER],
            )
            booking = self.service.get_booking(parts[2])
            route = self.grab_client.get_route(
                [
                    {
                        "latitude": float(booking["pickup_latitude"]),
                        "longitude": float(booking["pickup_longitude"]),
                    },
                    {
                        "latitude": float(booking["dropoff_latitude"]),
                        "longitude": float(booking["dropoff_longitude"]),
                    },
                ],
                vehicle_type_to_grab_profile(str(booking["vehicle_type"])),
            )
            return HTTPStatus.OK, route

        if method == "POST" and len(parts) == 3 and parts[0] == "trips" and parts[2] == "status":
            self._require_roles(current_user, [UserRole.DRIVER, UserRole.FLEET_COMMANDER])
            return HTTPStatus.OK, self.service.update_trip_status(parts[1], payload)

        if method == "GET" and len(parts) == 3 and parts[0] == "trips" and parts[2] == "history":
            self._require_roles(
                current_user,
                [UserRole.FLEET_COMMANDER, UserRole.VEHICLE_USER, UserRole.DRIVER],
            )
            return HTTPStatus.OK, self.service.get_trip_history(parts[1])

        raise NotFoundError(f"route {method} {path} was not found")

    def _authenticate_request(self, environ, method: str, path: str) -> Optional[User]:  # type: ignore[no-untyped-def]
        if (method, path) in {
            ("GET", "/health"),
            ("GET", "/app/commander"),
            ("GET", "/app/driver"),
            ("GET", "/app/user"),
            ("GET", "/grab/style.json"),
            ("POST", "/auth/register"),
            ("POST", "/auth/login"),
        }:
            return None
        if method == "GET" and path.startswith("/postal-codes/"):
            return None
        if method == "GET" and path.startswith("/grab/raw/"):
            return None

        token = environ.get("HTTP_X_AUTH_TOKEN")
        if not token:
            raise AuthenticationError("missing or invalid authentication token")
        return self.service.authenticate_token(str(token))

    def _require_roles(
        self, current_user: Optional[User], allowed_roles: list[UserRole]
    ) -> None:
        if current_user is None:
            raise AuthenticationError("missing or invalid authentication token")
        self.service.require_role(current_user, allowed_roles)

    def _serve_static(self, filename: str, start_response):  # type: ignore[no-untyped-def]
        static_path = Path(__file__).resolve().parent / "static" / filename
        content = static_path.read_bytes()
        start_response(
            "200 OK",
            [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Content-Length", str(len(content))),
            ],
        )
        return [content]

    def _serve_json_payload(self, payload: Dict[str, object], start_response):  # type: ignore[no-untyped-def]
        response = json.dumps(payload).encode("utf-8")
        start_response(
            "200 OK",
            [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(response))),
            ],
        )
        return [response]

    def _serve_grab_proxy(self, path: str, start_response):  # type: ignore[no-untyped-def]
        raw_path = path[len("/grab/raw/") :]
        body, content_type = self.grab_client.proxy_path(raw_path)
        start_response(
            "200 OK",
            [
                ("Content-Type", content_type),
                ("Content-Length", str(len(body))),
            ],
        )
        return [body]

    @staticmethod
    def _read_json(environ) -> Dict[str, object]:  # type: ignore[no-untyped-def]
        try:
            content_length = int(environ.get("CONTENT_LENGTH") or "0")
        except ValueError:
            content_length = 0

        if content_length <= 0:
            return {}

        raw_body = environ["wsgi.input"].read(content_length)
        if not raw_body:
            return {}

        data = json.loads(raw_body.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValidationError("JSON body must be an object")
        return data


def create_app() -> VehicleTrackingAPI:
    """Create the WSGI application."""
    config = load_config()
    service = VehicleTrackingService(build_default_store(config.database_path))
    return VehicleTrackingAPI(
        service=service,
        grab_client=GrabMapsClient(config),
        config=config,
        postal_codes=PostalCodeDirectory(config.postal_code_data_path),
    )


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the local development server."""
    app = create_app()
    print(f"Vehicle tracking MVP server listening at http://{host}:{port}")
    with make_server(host, port, app) as server:
        server.serve_forever()

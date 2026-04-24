"""Tests for the vehicle tracking MVP service layer."""

from __future__ import annotations

import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from vehicle_tracking.api import VehicleTrackingAPI
from vehicle_tracking.config import AppConfig
from vehicle_tracking.grab import FakeGrabMapsClient, GrabMapsClient, GrabMapsError
from vehicle_tracking.postal_codes import FakePostalCodeDirectory
from vehicle_tracking.models import BookingStatus, DriverAvailability, VehicleStatus
from vehicle_tracking.services import DispatchError, ValidationError, VehicleTrackingService
from vehicle_tracking.store import InMemoryStore, SQLiteStore


class VehicleTrackingServiceTests(unittest.TestCase):
    """Exercise the core MVP service flows."""

    def setUp(self) -> None:
        self.service = VehicleTrackingService(InMemoryStore())
        seeded = self.service.seed_demo_data()
        self.drivers = seeded["drivers"]
        self.vehicles = seeded["vehicles"]

    def test_booking_auto_assigns_nearest_eligible_driver(self) -> None:
        booking = self.service.create_booking(
            {
                "requester_name": "Elaine",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            }
        )

        self.assertEqual(booking["status"], BookingStatus.ASSIGNED.value)
        self.assertIn("trip", booking)
        self.assertEqual(booking["trip"]["driver_id"], self.drivers[0]["id"])

    def test_booking_rejects_when_no_eligible_vehicle_exists(self) -> None:
        self.service.set_driver_availability(
            self.drivers[0]["id"], {"availability": DriverAvailability.OFFLINE.value}
        )

        with self.assertRaises(DispatchError):
            self.service.create_booking(
                {
                    "requester_name": "Farah",
                    "requester_type": "employee",
                    "pickup_latitude": 1.2910,
                    "pickup_longitude": 103.8520,
                    "dropoff_latitude": 1.3050,
                    "dropoff_longitude": 103.8310,
                    "vehicle_type": "car",
                }
            )

    def test_trip_status_updates_release_vehicle_when_complete(self) -> None:
        booking = self.service.create_booking(
            {
                "requester_name": "Gavin",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            }
        )
        trip_id = booking["trip"]["id"]

        self.service.update_trip_status(trip_id, {"status": "driver_en_route"})
        self.service.update_trip_status(trip_id, {"status": "arrived"})
        self.service.update_trip_status(trip_id, {"status": "in_progress"})
        self.service.update_trip_status(trip_id, {"status": "completed"})

        trip = self.service.store.get_trip(trip_id)
        vehicle = self.service.store.get_vehicle(booking["trip"]["vehicle_id"])
        self.assertIsNotNone(trip)
        self.assertEqual(trip.status, BookingStatus.COMPLETED)
        self.assertIsNotNone(vehicle)
        self.assertEqual(vehicle.status, VehicleStatus.AVAILABLE)

    def test_invalid_vehicle_type_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.create_vehicle({"label": "Heavy Truck", "vehicle_type": "truck"})


class VehicleTrackingAPITests(unittest.TestCase):
    """Smoke tests for the minimal HTTP layer."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = str(Path(self.temp_dir.name) / "vehicle_tracking.db")
        service = VehicleTrackingService(SQLiteStore(database_path))
        config = AppConfig(
            database_path=database_path,
            postal_code_data_path="LatestPostalCode.csv",
            grab_maps_api_key="test-api-key",
            grab_maps_base_url="https://maps.example.com",
        )
        self.api = VehicleTrackingAPI(
            service=service,
            grab_client=FakeGrabMapsClient(),
            config=config,
            postal_codes=FakePostalCodeDirectory(),
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _request(self, method: str, path: str, payload=None):
        raw_body = b""
        if payload is not None:
            raw_body = json.dumps(payload).encode("utf-8")

        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "CONTENT_LENGTH": str(len(raw_body)),
            "wsgi.input": BytesIO(raw_body),
        }
        return self._request_with_environ(environ)

    def _request_authed(self, method: str, path: str, token: str, payload=None):
        raw_body = b""
        if payload is not None:
            raw_body = json.dumps(payload).encode("utf-8")

        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "CONTENT_LENGTH": str(len(raw_body)),
            "wsgi.input": BytesIO(raw_body),
            "HTTP_X_AUTH_TOKEN": token,
        }
        return self._request_with_environ(environ)

    def _request_with_environ(self, environ):
        
        captured = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = headers

        body = b"".join(self.api(environ, start_response))
        headers = dict(captured["headers"])
        if headers.get("Content-Type", "").startswith("application/json"):
            return captured["status"], json.loads(body.decode("utf-8"))
        return captured["status"], body.decode("utf-8")

    def _register_and_login(self, role: str, email: str):
        self._request(
            "POST",
            "/auth/register",
            {
                "email": email,
                "password": "secret123",
                "role": role,
                "display_name": email.split("@")[0],
            },
        )
        _, body = self._request(
            "POST",
            "/auth/login",
            {"email": email, "password": "secret123"},
        )
        return body["token"]

    def test_health_endpoint(self) -> None:
        status, body = self._request("GET", "/health")
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["status"], "ok")

    def test_postal_code_lookup_returns_coordinates(self) -> None:
        status, body = self._request("GET", "/postal-codes/018906")
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["postal_code"], "018906")
        self.assertEqual(body["place_name"], "SINGAPORE CHINESE CULTURAL CENTRE")

    def test_seed_then_list_vehicles(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "ops@example.com")
        self._request_authed("POST", "/seed", commander_token)
        status, body = self._request_authed("GET", "/vehicles", commander_token)
        self.assertTrue(status.startswith("200"))
        self.assertEqual(len(body["items"]), 3)

    def test_protected_endpoint_requires_authentication(self) -> None:
        status, body = self._request("GET", "/vehicles")
        self.assertTrue(status.startswith("401"))
        self.assertIn("authentication token", body["error"])

    def test_vehicle_user_can_create_booking_after_login(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "commander@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "rider@example.com")

        status, body = self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "Rider",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        self.assertTrue(status.startswith("201"))
        self.assertEqual(body["status"], BookingStatus.ASSIGNED.value)
        self.assertIsNotNone(body["requester_user_id"])

    def test_commander_dashboard_summary_is_available(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "summary@example.com")
        self._request_authed("POST", "/seed", commander_token)
        status, body = self._request_authed("GET", "/dashboard/summary", commander_token)
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["vehicles"]["total"], 3)
        self.assertEqual(body["drivers"]["online"], 3)
        self.assertEqual(body["alerts"]["open"], 0)

    def test_commander_app_static_page_is_served(self) -> None:
        status, body = self._request("GET", "/app/commander")
        self.assertTrue(status.startswith("200"))
        self.assertIn("Fleet Commander Console", body)

    def test_grab_style_proxy_returns_json(self) -> None:
        status, body = self._request("GET", "/grab/style.json")
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["version"], 8)

    def test_grab_status_is_available(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "grabstatus@example.com")
        status, body = self._request_authed("GET", "/grab/status", commander_token)
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["provider"], "grab_maps")

    def test_grab_booking_route_is_available(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "route@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "maps@example.com")
        _, booking = self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "Maps Rider",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        status, body = self._request_authed(
            "GET",
            f"/grab/bookings/{booking['id']}/route",
            commander_token,
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["code"], "ok")

    def test_dashboard_live_map_returns_seeded_locations(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "livemap@example.com")
        self._request_authed("POST", "/seed", commander_token)
        status, body = self._request_authed("GET", "/dashboard/live-map", commander_token)
        self.assertTrue(status.startswith("200"))
        self.assertEqual(len(body["items"]), 3)

    def test_commander_can_list_dispatch_candidates(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "candidates@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "candidateuser@example.com")
        _, booking = self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "Candidate User",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        status, body = self._request_authed(
            "GET",
            f"/bookings/{booking['id']}/candidates",
            commander_token,
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["items"], [])

    def test_driver_app_static_page_is_served(self) -> None:
        status, body = self._request("GET", "/app/driver")
        self.assertTrue(status.startswith("200"))
        self.assertIn("Vehicle Driver Console", body)

    def test_commander_can_reassign_booking(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "reassign@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "reassignuser@example.com")
        _, vehicle = self._request_authed(
            "POST",
            "/vehicles",
            commander_token,
            {"label": "Backup Sedan", "vehicle_type": "car", "status": "available"},
        )
        _, driver = self._request_authed(
            "POST",
            "/drivers",
            commander_token,
            {
                "name": "Backup Driver",
                "phone": "+65-90009998",
                "assigned_vehicle_id": vehicle["id"],
                "eligible_vehicle_types": ["car"],
                "availability": "online",
            },
        )
        self._request_authed(
            "POST",
            f"/drivers/{driver['id']}/location",
            commander_token,
            {"latitude": 1.2950, "longitude": 103.8525, "accuracy_meters": 5},
        )
        _, booking = self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "Reassign User",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        status, body = self._request_authed(
            "POST",
            f"/bookings/{booking['id']}/reassign",
            commander_token,
            {"driver_id": driver["id"]},
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["trip"]["driver_id"], driver["id"])

    def test_commander_can_cancel_booking(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "cancel@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "canceluser@example.com")
        _, booking = self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "Cancel User",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        status, body = self._request_authed(
            "POST",
            f"/bookings/{booking['id']}/cancel",
            commander_token,
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["status"], "cancelled")

    def test_trip_history_returns_locations_and_events(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "history@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "historyuser@example.com")
        _, booking = self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "History User",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        _, login = self._request(
            "POST",
            "/auth/login",
            {"email": "alicia.tan@driver.local", "password": "secret123"},
        )
        self._request_authed(
            "POST",
            "/driver/me/location",
            login["token"],
            {"latitude": 1.2915, "longitude": 103.8521, "accuracy_meters": 5},
        )
        self._request_authed(
            "POST",
            "/driver/me/trip/status",
            login["token"],
            {"status": "driver_en_route"},
        )
        self._request_authed(
            "POST",
            "/driver/me/location",
            login["token"],
            {"latitude": 1.2950, "longitude": 103.8460, "accuracy_meters": 5},
        )
        status, body = self._request_authed(
            "GET",
            f"/trips/{booking['trip']['id']}/history",
            commander_token,
        )
        self.assertTrue(status.startswith("200"))
        self.assertGreaterEqual(len(body["locations"]), 2)
        self.assertEqual(body["events"][0]["status"], "assigned")
        self.assertEqual(body["events"][-1]["status"], "driver_en_route")

    def test_operational_alerts_are_generated_from_trip_locations(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "opsalerts@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "opsalertuser@example.com")
        _, booking = self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "Ops Alert User",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        _, login = self._request(
            "POST",
            "/auth/login",
            {"email": "alicia.tan@driver.local", "password": "secret123"},
        )

        self._request_authed(
            "POST",
            "/driver/me/location",
            login["token"],
            {
                "latitude": 1.2910,
                "longitude": 103.8520,
                "accuracy_meters": 5,
                "timestamp": "2026-04-24T06:00:00+00:00",
            },
        )
        self._request_authed(
            "POST",
            "/driver/me/trip/status",
            login["token"],
            {"status": "driver_en_route"},
        )
        self._request_authed(
            "POST",
            "/driver/me/trip/status",
            login["token"],
            {"status": "arrived"},
        )
        self._request_authed(
            "POST",
            "/driver/me/trip/status",
            login["token"],
            {"status": "in_progress"},
        )
        self._request_authed(
            "POST",
            "/driver/me/location",
            login["token"],
            {
                "latitude": 1.3350,
                "longitude": 103.9000,
                "accuracy_meters": 5,
                "timestamp": "2026-04-24T06:03:00+00:00",
            },
        )
        self._request_authed(
            "POST",
            "/driver/me/location",
            login["token"],
            {
                "latitude": 1.33501,
                "longitude": 103.90001,
                "accuracy_meters": 5,
                "timestamp": "2026-04-24T06:10:00+00:00",
            },
        )
        self._request_authed(
            "POST",
            "/driver/me/location",
            login["token"],
            {
                "latitude": 1.3050,
                "longitude": 103.8310,
                "accuracy_meters": 5,
                "timestamp": "2026-04-24T06:15:00+00:00",
            },
        )

        status, body = self._request_authed("GET", "/alerts", commander_token)
        self.assertTrue(status.startswith("200"))
        alert_types = {item["alert_type"] for item in body["items"] if item.get("booking_id") == booking["id"]}
        self.assertIn("pickup_geofence_entered", alert_types)
        self.assertIn("route_deviation", alert_types)
        self.assertIn("prolonged_stop", alert_types)
        self.assertIn("dropoff_geofence_entered", alert_types)

    def test_user_app_static_page_is_served(self) -> None:
        status, body = self._request("GET", "/app/user")
        self.assertTrue(status.startswith("200"))
        self.assertIn("Vehicle User Console", body)

    def test_vehicle_user_can_fetch_personal_bookings_only(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "userbookings@example.com")
        self._request_authed("POST", "/seed", commander_token)
        user_a_token = self._register_and_login("vehicle_user", "a@example.com")
        user_b_token = self._register_and_login("vehicle_user", "b@example.com")

        self._request_authed(
            "POST",
            "/user/me/bookings",
            user_a_token,
            {
                "requester_name": "User A",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        self._request_authed(
            "POST",
            "/user/me/bookings",
            user_b_token,
            {
                "requester_name": "User B",
                "requester_type": "employee",
                "pickup_latitude": 1.3000,
                "pickup_longitude": 103.8400,
                "dropoff_latitude": 1.3200,
                "dropoff_longitude": 103.8200,
                "vehicle_type": "bicycle",
            },
        )

        status, body = self._request_authed("GET", "/user/me/bookings", user_a_token)
        self.assertTrue(status.startswith("200"))
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["items"][0]["requester_name"], "User A")

    def test_vehicle_user_can_cancel_own_booking(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "usercancelops@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "cancelmine@example.com")
        _, booking = self._request_authed(
            "POST",
            "/user/me/bookings",
            vehicle_user_token,
            {
                "requester_name": "Cancel Mine",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        status, body = self._request_authed(
            "POST",
            f"/user/me/bookings/{booking['id']}/cancel",
            vehicle_user_token,
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["status"], "cancelled")

    def test_seed_creates_driver_login_and_driver_home(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "driverseed@example.com")
        self._request_authed("POST", "/seed", commander_token)
        _, login = self._request(
            "POST",
            "/auth/login",
            {"email": "alicia.tan@driver.local", "password": "secret123"},
        )
        status, body = self._request_authed("GET", "/driver/me", login["token"])
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["driver"]["name"], "Alicia Tan")

    def test_driver_can_update_own_availability(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "driveravail@example.com")
        self._request_authed("POST", "/seed", commander_token)
        _, login = self._request(
            "POST",
            "/auth/login",
            {"email": "alicia.tan@driver.local", "password": "secret123"},
        )
        status, body = self._request_authed(
            "POST",
            "/driver/me/availability",
            login["token"],
            {"availability": "offline"},
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["availability"], "offline")

    def test_driver_can_progress_own_trip(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "drivertrip@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "triprider@example.com")
        self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "Trip Rider",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        _, login = self._request(
            "POST",
            "/auth/login",
            {"email": "alicia.tan@driver.local", "password": "secret123"},
        )
        status, body = self._request_authed(
            "POST",
            "/driver/me/trip/status",
            login["token"],
            {"status": "driver_en_route"},
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body["status"], "driver_en_route")

    def test_driver_can_report_issue_alert(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "driverissue@example.com")
        self._request_authed("POST", "/seed", commander_token)
        _, login = self._request(
            "POST",
            "/auth/login",
            {"email": "alicia.tan@driver.local", "password": "secret123"},
        )
        status, body = self._request_authed(
            "POST",
            "/driver/me/issue",
            login["token"],
            {"issue_type": "sos", "level": "critical", "message": "Flat tire near pickup"},
        )
        self.assertTrue(status.startswith("201"))
        self.assertEqual(body["alert_type"], "sos")
        self.assertEqual(body["level"], "critical")

    def test_commander_can_list_and_resolve_alerts(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "alerts@example.com")
        self._request_authed("POST", "/seed", commander_token)
        _, login = self._request(
            "POST",
            "/auth/login",
            {"email": "alicia.tan@driver.local", "password": "secret123"},
        )
        _, created = self._request_authed(
            "POST",
            "/driver/me/issue",
            login["token"],
            {"issue_type": "issue_report", "message": "Heavy traffic", "level": "warning"},
        )
        status, body = self._request_authed("GET", "/alerts", commander_token)
        self.assertTrue(status.startswith("200"))
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["items"][0]["id"], created["id"])

        status, resolved = self._request_authed(
            "POST",
            f"/alerts/{created['id']}/resolve",
            commander_token,
        )
        self.assertTrue(status.startswith("200"))
        self.assertIsNotNone(resolved["resolved_at"])

    def test_user_home_includes_booking_alerts(self) -> None:
        commander_token = self._register_and_login("fleet_commander", "useralerts@example.com")
        self._request_authed("POST", "/seed", commander_token)
        vehicle_user_token = self._register_and_login("vehicle_user", "alertuser@example.com")
        self._request_authed(
            "POST",
            "/bookings",
            vehicle_user_token,
            {
                "requester_name": "Alert User",
                "requester_type": "customer",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            },
        )
        _, login = self._request(
            "POST",
            "/auth/login",
            {"email": "alicia.tan@driver.local", "password": "secret123"},
        )
        self._request_authed(
            "POST",
            "/driver/me/issue",
            login["token"],
            {"issue_type": "issue_report", "message": "Delayed arrival", "level": "warning"},
        )
        status, home = self._request_authed("GET", "/user/me", vehicle_user_token)
        self.assertTrue(status.startswith("200"))
        self.assertEqual(len(home["alerts"]), 1)
        self.assertEqual(home["bookings"][0]["alerts"][0]["message"], "Delayed arrival")


class GrabMapsClientTests(unittest.TestCase):
    """Verify Grab status messaging degrades cleanly."""

    def test_get_status_returns_fallback_when_style_lookup_fails(self) -> None:
        client = GrabMapsClient(
            AppConfig(
                database_path=":memory:",
                postal_code_data_path="LatestPostalCode.csv",
                grab_maps_api_key="test-api-key",
                grab_maps_base_url="https://maps.example.com",
            )
        )

        def raise_style_error() -> None:
            raise GrabMapsError("403 raw upstream html")

        client.get_style = raise_style_error  # type: ignore[method-assign]
        status = client.get_status()

        self.assertEqual(status["provider"], "grab_maps")
        self.assertEqual(status["status"], "fallback")
        self.assertIn("fallback map", status["message"])


class SQLitePersistenceTests(unittest.TestCase):
    """Verify data persists across service instances."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = str(Path(self.temp_dir.name) / "vehicle_tracking.db")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_seeded_data_persists_between_service_instances(self) -> None:
        first_service = VehicleTrackingService(SQLiteStore(self.database_path))
        first_service.seed_demo_data()

        second_service = VehicleTrackingService(SQLiteStore(self.database_path))
        vehicles = second_service.list_vehicles()
        drivers = second_service.list_drivers()

        self.assertEqual(len(vehicles), 3)
        self.assertEqual(len(drivers), 3)

    def test_seed_backfills_driver_logins_when_fleet_already_exists(self) -> None:
        store = SQLiteStore(self.database_path)
        first_service = VehicleTrackingService(store)
        seeded = first_service.seed_demo_data()
        driver_id = seeded["drivers"][0]["id"]

        with store._connect() as connection:  # type: ignore[attr-defined]
            connection.execute("DELETE FROM users WHERE role = 'driver'")

        second_service = VehicleTrackingService(SQLiteStore(self.database_path))
        second_service.seed_demo_data()
        user = second_service.store.get_user_by_email("alicia.tan@driver.local")

        self.assertIsNotNone(user)
        self.assertEqual(user.driver_id, driver_id)

    def test_booking_and_trip_state_persist_between_service_instances(self) -> None:
        first_service = VehicleTrackingService(SQLiteStore(self.database_path))
        first_service.seed_demo_data()
        booking = first_service.create_booking(
            {
                "requester_name": "Hui Min",
                "requester_type": "employee",
                "pickup_latitude": 1.2910,
                "pickup_longitude": 103.8520,
                "dropoff_latitude": 1.3050,
                "dropoff_longitude": 103.8310,
                "vehicle_type": "car",
            }
        )
        trip_id = booking["trip"]["id"]
        first_service.update_trip_status(trip_id, {"status": "driver_en_route"})

        second_service = VehicleTrackingService(SQLiteStore(self.database_path))
        persisted_booking = second_service.get_booking(booking["id"])
        persisted_trip = second_service.store.get_trip(trip_id)

        self.assertEqual(persisted_booking["status"], BookingStatus.DRIVER_EN_ROUTE.value)
        self.assertIsNotNone(persisted_trip)
        self.assertEqual(persisted_trip.status, BookingStatus.DRIVER_EN_ROUTE)


if __name__ == "__main__":
    unittest.main()

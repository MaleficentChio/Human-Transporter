"""Business services for the vehicle tracking MVP."""

from __future__ import annotations

import hashlib
import math
from typing import Dict, List, Optional

from vehicle_tracking.models import (
    Alert,
    AlertLevel,
    Booking,
    BookingStatus,
    Driver,
    DriverAvailability,
    LocationUpdate,
    Session,
    Trip,
    TripEvent,
    User,
    UserRole,
    Vehicle,
    VehicleStatus,
    VehicleType,
    utc_now,
)
from vehicle_tracking.store import Store


class ValidationError(ValueError):
    """Raised when input fails validation."""


class NotFoundError(LookupError):
    """Raised when a record is missing."""


class DispatchError(RuntimeError):
    """Raised when automatic dispatch cannot be completed."""


class AuthenticationError(PermissionError):
    """Raised when authentication fails."""


class AuthorizationError(PermissionError):
    """Raised when an action is not permitted."""


VALID_TRIP_TRANSITIONS = {
    BookingStatus.ASSIGNED: {BookingStatus.DRIVER_EN_ROUTE, BookingStatus.CANCELLED},
    BookingStatus.DRIVER_EN_ROUTE: {BookingStatus.ARRIVED, BookingStatus.CANCELLED},
    BookingStatus.ARRIVED: {BookingStatus.IN_PROGRESS, BookingStatus.CANCELLED},
    BookingStatus.IN_PROGRESS: {BookingStatus.COMPLETED},
    BookingStatus.COMPLETED: set(),
    BookingStatus.CANCELLED: set(),
    BookingStatus.REQUESTED: {BookingStatus.ASSIGNED, BookingStatus.CANCELLED},
}

PICKUP_GEOFENCE_RADIUS_KM = 0.15
DROPOFF_GEOFENCE_RADIUS_KM = 0.15
PROLONGED_STOP_DISTANCE_KM = 0.05
PROLONGED_STOP_MINUTES = 5
ROUTE_DEVIATION_THRESHOLD_KM = 0.5


class VehicleTrackingService:
    """Main application service for the MVP backend."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def create_vehicle(self, payload: Dict[str, object]) -> Dict[str, object]:
        """Create a vehicle."""
        vehicle = Vehicle(
            label=self._require_str(payload, "label"),
            vehicle_type=self._parse_vehicle_type(payload.get("vehicle_type")),
            status=self._parse_vehicle_status(payload.get("status", "available")),
        )
        self.store.add_vehicle(vehicle)
        return vehicle.to_dict()

    def register_user(self, payload: Dict[str, object]) -> Dict[str, object]:
        """Register an application user."""
        email = self._require_str(payload, "email").lower()
        if self.store.get_user_by_email(email):
            raise ValidationError("email is already registered")

        user = User(
            email=email,
            password_hash=self._hash_password(self._require_str(payload, "password")),
            role=self._parse_user_role(payload.get("role")),
            display_name=self._require_str(payload, "display_name"),
            driver_id=self._optional_driver_id(payload),
        )
        self.store.add_user(user)
        return user.to_dict()

    def login_user(self, payload: Dict[str, object]) -> Dict[str, object]:
        """Authenticate a user and create a session."""
        email = self._require_str(payload, "email").lower()
        password = self._require_str(payload, "password")
        user = self.store.get_user_by_email(email)
        if user is None or user.password_hash != self._hash_password(password):
            raise AuthenticationError("invalid email or password")

        session = Session(user_id=user.id)
        self.store.add_session(session)
        return {"token": session.token, "user": user.to_dict()}

    def authenticate_token(self, token: str) -> User:
        """Resolve a session token to a user."""
        session = self.store.get_session(token)
        if session is None:
            raise AuthenticationError("missing or invalid authentication token")
        user = self.store.get_user(session.user_id)
        if user is None:
            raise AuthenticationError("session user was not found")
        return user

    def list_vehicles(self) -> List[Dict[str, object]]:
        """List vehicles."""
        return [vehicle.to_dict() for vehicle in self.store.list_vehicles()]

    def create_driver(self, payload: Dict[str, object]) -> Dict[str, object]:
        """Create a driver."""
        assigned_vehicle_id = self._require_str(payload, "assigned_vehicle_id")
        if not self.store.get_vehicle(assigned_vehicle_id):
            raise ValidationError("assigned_vehicle_id does not reference a vehicle")

        eligible_types = payload.get("eligible_vehicle_types")
        if not isinstance(eligible_types, list) or not eligible_types:
            raise ValidationError("eligible_vehicle_types must be a non-empty list")

        driver = Driver(
            name=self._require_str(payload, "name"),
            phone=self._require_str(payload, "phone"),
            assigned_vehicle_id=assigned_vehicle_id,
            eligible_vehicle_types=[
                self._parse_vehicle_type(vehicle_type) for vehicle_type in eligible_types
            ],
            availability=self._parse_availability(payload.get("availability", "offline")),
        )
        self.store.add_driver(driver)
        return driver.to_dict()

    def list_drivers(self) -> List[Dict[str, object]]:
        """List drivers."""
        return [driver.to_dict() for driver in self.store.list_drivers()]

    def get_driver_home(self, user: User) -> Dict[str, object]:
        """Return the driver-focused home payload for the authenticated driver."""
        driver = self._get_driver_for_user(user)
        vehicle = self.store.get_vehicle(driver.assigned_vehicle_id)
        location = self.store.get_location(driver.id)
        trip = self._find_active_trip_for_driver(driver.id)

        payload = {
            "user": user.to_dict(),
            "driver": driver.to_dict(),
            "vehicle": vehicle.to_dict() if vehicle else None,
            "location": location.to_dict() if location else None,
            "active_trip": None,
        }
        if trip:
            booking = self.store.get_booking(trip.booking_id)
            payload["active_trip"] = {
                "trip": trip.to_dict(),
                "booking": booking.to_dict() if booking else None,
            }
        payload["alerts"] = self.list_driver_alerts(driver.id)
        return payload

    def set_driver_availability(
        self, driver_id: str, payload: Dict[str, object]
    ) -> Dict[str, object]:
        """Update driver availability."""
        driver = self._get_driver(driver_id)
        driver.availability = self._parse_availability(payload.get("availability"))
        self.store.update_driver(driver)
        if driver.availability == DriverAvailability.OFFLINE:
            trip = self._find_active_trip_for_driver(driver.id)
            if trip:
                self._create_alert(
                    alert_type="driver_offline",
                    level=AlertLevel.CRITICAL,
                    message=f"{driver.name} went offline during an active trip.",
                    booking_id=trip.booking_id,
                    trip_id=trip.id,
                    driver_id=driver.id,
                )
        return driver.to_dict()

    def update_driver_location(
        self, driver_id: str, payload: Dict[str, object]
    ) -> Dict[str, object]:
        """Store a location update for a driver."""
        self._get_driver(driver_id)
        previous_location = self.store.get_location(driver_id)
        location = LocationUpdate(
            driver_id=driver_id,
            latitude=self._require_float(payload, "latitude"),
            longitude=self._require_float(payload, "longitude"),
            accuracy_meters=self._require_float(payload, "accuracy_meters"),
            timestamp=self._optional_timestamp(payload),
        )
        self.store.save_location(location)
        trip = self._find_active_trip_for_driver(driver_id)
        if trip is not None:
            booking = self._get_booking(trip.booking_id)
            self._evaluate_operational_alerts(booking, trip, location, previous_location)
        return location.to_dict()

    def update_authenticated_driver_location(
        self, user: User, payload: Dict[str, object]
    ) -> Dict[str, object]:
        """Update the current driver's location."""
        driver = self._get_driver_for_user(user)
        return self.update_driver_location(driver.id, payload)

    def create_booking(self, payload: Dict[str, object]) -> Dict[str, object]:
        """Create and auto-dispatch a booking."""
        booking = Booking(
            requester_name=self._require_str(payload, "requester_name"),
            requester_type=self._require_str(payload, "requester_type"),
            requester_user_id=self._optional_str(payload, "requester_user_id"),
            pickup_latitude=self._require_float(payload, "pickup_latitude"),
            pickup_longitude=self._require_float(payload, "pickup_longitude"),
            dropoff_latitude=self._require_float(payload, "dropoff_latitude"),
            dropoff_longitude=self._require_float(payload, "dropoff_longitude"),
            vehicle_type=self._parse_vehicle_type(payload.get("vehicle_type")),
            notes=str(payload.get("notes", "")),
            scheduled_for=payload.get("scheduled_for")
            if payload.get("scheduled_for") is None
            else str(payload.get("scheduled_for")),
        )
        self.store.add_booking(booking)

        trip = self._dispatch_booking(booking)
        booking.assigned_trip_id = trip.id
        booking.status = BookingStatus.ASSIGNED
        booking.updated_at = utc_now()
        self.store.update_booking(booking)
        return self.get_booking(booking.id)

    def create_user_booking(self, user: User, payload: Dict[str, object]) -> Dict[str, object]:
        """Create a booking owned by the authenticated vehicle user."""
        if user.role != UserRole.VEHICLE_USER:
            raise AuthorizationError("user is not a vehicle user")
        request_payload = dict(payload)
        request_payload["requester_user_id"] = user.id
        if "requester_name" not in request_payload:
            request_payload["requester_name"] = user.display_name
        if "requester_type" not in request_payload:
            request_payload["requester_type"] = "customer"
        return self.create_booking(request_payload)

    def set_authenticated_driver_availability(
        self, user: User, payload: Dict[str, object]
    ) -> Dict[str, object]:
        """Update the current driver's availability."""
        driver = self._get_driver_for_user(user)
        return self.set_driver_availability(driver.id, payload)

    def get_booking(self, booking_id: str) -> Dict[str, object]:
        """Get a booking with its trip, if any."""
        booking = self._get_booking(booking_id)
        data = self._booking_with_trip(booking)
        return data

    def get_trip_history(self, trip_id: str) -> Dict[str, object]:
        """Return replayable history for a trip."""
        trip = self._get_trip(trip_id)
        booking = self._get_booking(trip.booking_id)
        events = [event.to_dict() for event in self.store.list_trip_events(trip.id)]
        ended_at = None
        if trip.status in {BookingStatus.COMPLETED, BookingStatus.CANCELLED}:
            ended_at = trip.updated_at
        locations = [
            location.to_dict()
            for location in self.store.list_location_history(trip.driver_id, trip.created_at, ended_at)
        ]
        return {
            "trip": trip.to_dict(),
            "booking": booking.to_dict(),
            "events": events,
            "locations": locations,
        }

    def list_booking_dispatch_candidates(self, booking_id: str) -> List[Dict[str, object]]:
        """List drivers eligible for manual reassignment of a booking."""
        booking = self._get_booking(booking_id)
        current_trip = self.store.get_trip(booking.assigned_trip_id) if booking.assigned_trip_id else None
        candidates = self._collect_dispatch_candidates(
            booking,
            exclude_driver_id=current_trip.driver_id if current_trip else None,
        )
        items: List[Dict[str, object]] = []
        for distance, driver, vehicle in candidates:
            location = self.store.get_location(driver.id)
            items.append(
                {
                    "driver": driver.to_dict(),
                    "vehicle": vehicle.to_dict(),
                    "distance_km": round(distance, 3),
                    "location": location.to_dict() if location else None,
                }
            )
        return items

    def reassign_booking(self, booking_id: str, payload: Dict[str, object]) -> Dict[str, object]:
        """Manually reassign a booking to a specific driver."""
        booking = self._get_booking(booking_id)
        if booking.status in {BookingStatus.IN_PROGRESS, BookingStatus.COMPLETED, BookingStatus.CANCELLED}:
            raise ValidationError("booking cannot be reassigned in its current status")

        target_driver_id = self._require_str(payload, "driver_id")
        driver = self._get_driver(target_driver_id)
        vehicle = self.store.get_vehicle(driver.assigned_vehicle_id)
        if vehicle is None:
            raise ValidationError("selected driver does not have an assigned vehicle")
        if driver.availability != DriverAvailability.ONLINE:
            raise DispatchError("selected driver is not online")
        if vehicle.status != VehicleStatus.AVAILABLE:
            raise DispatchError("selected driver vehicle is not available")
        if booking.vehicle_type not in driver.eligible_vehicle_types:
            raise DispatchError("selected driver is not eligible for this vehicle type")
        if self.store.get_location(driver.id) is None:
            raise DispatchError("selected driver does not have a live location")

        previous_trip = self.store.get_trip(booking.assigned_trip_id) if booking.assigned_trip_id else None
        if previous_trip:
            previous_vehicle = self.store.get_vehicle(previous_trip.vehicle_id)
            if previous_vehicle:
                previous_vehicle.status = VehicleStatus.AVAILABLE
                self.store.update_vehicle(previous_vehicle)
            previous_trip.driver_id = driver.id
            previous_trip.vehicle_id = vehicle.id
            previous_trip.status = BookingStatus.ASSIGNED
            previous_trip.updated_at = utc_now()
            self.store.update_trip(previous_trip)
            self.store.add_trip_event(
                TripEvent(trip_id=previous_trip.id, status=BookingStatus.ASSIGNED, created_at=previous_trip.updated_at)
            )
            trip = previous_trip
        else:
            trip = Trip(
                booking_id=booking.id,
                driver_id=driver.id,
                vehicle_id=vehicle.id,
                status=BookingStatus.ASSIGNED,
            )
            self.store.add_trip(trip)
            booking.assigned_trip_id = trip.id

        vehicle.status = VehicleStatus.BUSY
        self.store.update_vehicle(vehicle)
        booking.status = BookingStatus.ASSIGNED
        booking.updated_at = utc_now()
        self.store.update_booking(booking)

        self._create_alert(
            alert_type="manual_reassignment",
            level=AlertLevel.INFO,
            message=f"Booking {booking.id[-8:]} was manually reassigned to {driver.name}.",
            booking_id=booking.id,
            trip_id=trip.id,
            driver_id=driver.id,
        )
        return self.get_booking(booking.id)

    def cancel_booking(self, booking_id: str, actor_label: str = "Fleet Commander") -> Dict[str, object]:
        """Cancel a booking before completion."""
        booking = self._get_booking(booking_id)
        if booking.status in {BookingStatus.COMPLETED, BookingStatus.CANCELLED}:
            raise ValidationError("booking is already completed or cancelled")
        if booking.status == BookingStatus.IN_PROGRESS:
            raise ValidationError("in-progress bookings cannot be cancelled")

        if booking.assigned_trip_id:
            trip = self._get_trip(booking.assigned_trip_id)
            trip.status = BookingStatus.CANCELLED
            trip.updated_at = utc_now()
            self.store.update_trip(trip)
            self.store.add_trip_event(
                TripEvent(trip_id=trip.id, status=BookingStatus.CANCELLED, created_at=trip.updated_at)
            )
            vehicle = self.store.get_vehicle(trip.vehicle_id)
            if vehicle:
                vehicle.status = VehicleStatus.AVAILABLE
                self.store.update_vehicle(vehicle)

        booking.status = BookingStatus.CANCELLED
        booking.updated_at = utc_now()
        self.store.update_booking(booking)
        self._create_alert(
            alert_type="booking_cancelled",
            level=AlertLevel.WARNING,
            message=f"Booking {booking.id[-8:]} was cancelled by {actor_label}.",
            booking_id=booking.id,
            trip_id=booking.assigned_trip_id,
        )
        return self.get_booking(booking.id)

    def cancel_user_booking(self, user: User, booking_id: str) -> Dict[str, object]:
        """Allow a vehicle user to cancel their own booking."""
        if user.role != UserRole.VEHICLE_USER:
            raise AuthorizationError("user is not a vehicle user")
        booking = self._get_booking(booking_id)
        if booking.requester_user_id != user.id:
            raise AuthorizationError("booking does not belong to this vehicle user")
        return self.cancel_booking(booking_id, actor_label="Vehicle User")

    def list_bookings(self) -> List[Dict[str, object]]:
        """List bookings with any attached trip data."""
        return [self._booking_with_trip(booking) for booking in self.store.list_bookings()]

    def list_user_bookings(self, user: User) -> List[Dict[str, object]]:
        """List bookings belonging to the authenticated vehicle user."""
        if user.role != UserRole.VEHICLE_USER:
            raise AuthorizationError("user is not a vehicle user")
        items = []
        for booking in self.store.list_bookings():
            if booking.requester_user_id == user.id:
                items.append(self._booking_with_trip(booking))
        return items

    def get_user_home(self, user: User) -> Dict[str, object]:
        """Return the vehicle-user home payload."""
        bookings = self.list_user_bookings(user)
        active = None
        for booking in bookings:
            if booking["status"] in {
                BookingStatus.REQUESTED.value,
                BookingStatus.ASSIGNED.value,
                BookingStatus.DRIVER_EN_ROUTE.value,
                BookingStatus.ARRIVED.value,
                BookingStatus.IN_PROGRESS.value,
            }:
                active = booking
                break
        return {
            "user": user.to_dict(),
            "active_booking": active,
            "bookings": bookings,
            "alerts": self.list_user_alerts(user),
        }

    def list_alerts(self) -> List[Dict[str, object]]:
        """List operational alerts for the commander."""
        return [self._alert_with_context(alert) for alert in self.store.list_alerts()]

    def list_user_alerts(self, user: User) -> List[Dict[str, object]]:
        """List alerts tied to the authenticated user's bookings."""
        if user.role != UserRole.VEHICLE_USER:
            raise AuthorizationError("user is not a vehicle user")
        booking_ids = {
            booking.id for booking in self.store.list_bookings() if booking.requester_user_id == user.id
        }
        return [
            self._alert_with_context(alert)
            for alert in self.store.list_alerts()
            if alert.booking_id in booking_ids
        ]

    def list_driver_alerts(self, driver_id: str) -> List[Dict[str, object]]:
        """List alerts tied to the given driver."""
        return [
            self._alert_with_context(alert)
            for alert in self.store.list_alerts()
            if alert.driver_id == driver_id
        ]

    def list_booking_alerts(self, booking_id: str) -> List[Dict[str, object]]:
        """List alerts for a booking."""
        self._get_booking(booking_id)
        return [
            self._alert_with_context(alert)
            for alert in self.store.list_alerts()
            if alert.booking_id == booking_id
        ]

    def report_authenticated_driver_issue(
        self, user: User, payload: Dict[str, object]
    ) -> Dict[str, object]:
        """Create an issue or SOS alert for the current driver."""
        driver = self._get_driver_for_user(user)
        trip = self._find_active_trip_for_driver(driver.id)
        alert = self._create_alert(
            alert_type=self._require_str(payload, "issue_type"),
            level=self._parse_alert_level(payload.get("level", AlertLevel.WARNING.value)),
            message=self._require_str(payload, "message"),
            booking_id=trip.booking_id if trip else None,
            trip_id=trip.id if trip else None,
            driver_id=driver.id,
        )
        return self._alert_with_context(alert)

    def resolve_alert(self, alert_id: str) -> Dict[str, object]:
        """Resolve an active alert."""
        alert = self._get_alert(alert_id)
        alert.resolved_at = utc_now()
        self.store.update_alert(alert)
        return self._alert_with_context(alert)

    def dashboard_summary(self) -> Dict[str, object]:
        """Provide lightweight commander dashboard metrics."""
        bookings = self.store.list_bookings()
        vehicles = self.store.list_vehicles()
        drivers = self.store.list_drivers()
        alerts = self.store.list_alerts()

        return {
            "bookings": {
                "total": len(bookings),
                "requested": sum(1 for booking in bookings if booking.status == BookingStatus.REQUESTED),
                "assigned": sum(
                    1
                    for booking in bookings
                    if booking.status in {BookingStatus.ASSIGNED, BookingStatus.DRIVER_EN_ROUTE, BookingStatus.ARRIVED}
                ),
                "in_progress": sum(
                    1 for booking in bookings if booking.status == BookingStatus.IN_PROGRESS
                ),
                "completed": sum(
                    1 for booking in bookings if booking.status == BookingStatus.COMPLETED
                ),
            },
            "vehicles": {
                "total": len(vehicles),
                "available": sum(
                    1 for vehicle in vehicles if vehicle.status == VehicleStatus.AVAILABLE
                ),
                "busy": sum(1 for vehicle in vehicles if vehicle.status == VehicleStatus.BUSY),
                "offline": sum(
                    1 for vehicle in vehicles if vehicle.status == VehicleStatus.OFFLINE
                ),
            },
            "drivers": {
                "total": len(drivers),
                "online": sum(
                    1 for driver in drivers if driver.availability == DriverAvailability.ONLINE
                ),
                "offline": sum(
                    1 for driver in drivers if driver.availability == DriverAvailability.OFFLINE
                ),
            },
            "alerts": {
                "total": len(alerts),
                "open": sum(1 for alert in alerts if alert.resolved_at is None),
                "critical": sum(
                    1
                    for alert in alerts
                    if alert.resolved_at is None and alert.level == AlertLevel.CRITICAL
                ),
            },
        }

    def live_map_snapshot(self) -> List[Dict[str, object]]:
        """Provide the current fleet positions for map rendering."""
        items: List[Dict[str, object]] = []
        for driver in self.store.list_drivers():
            vehicle = self.store.get_vehicle(driver.assigned_vehicle_id)
            location = self.store.get_location(driver.id)
            items.append(
                {
                    "driver": driver.to_dict(),
                    "vehicle": vehicle.to_dict() if vehicle else None,
                    "location": location.to_dict() if location else None,
                }
            )
        return items

    def update_trip_status(
        self, trip_id: str, payload: Dict[str, object]
    ) -> Dict[str, object]:
        """Advance the trip lifecycle."""
        trip = self._get_trip(trip_id)
        booking = self._get_booking(trip.booking_id)
        next_status = self._parse_booking_status(payload.get("status"))

        allowed = VALID_TRIP_TRANSITIONS.get(trip.status, set())
        if next_status not in allowed:
            raise ValidationError(
                f"invalid trip status transition from {trip.status.value} to {next_status.value}"
            )

        trip.status = next_status
        trip.updated_at = utc_now()
        self.store.update_trip(trip)
        self.store.add_trip_event(TripEvent(trip_id=trip.id, status=next_status, created_at=trip.updated_at))
        booking.status = next_status
        booking.updated_at = utc_now()
        self.store.update_booking(booking)

        vehicle = self.store.get_vehicle(trip.vehicle_id)
        if vehicle:
            if next_status in {BookingStatus.COMPLETED, BookingStatus.CANCELLED}:
                vehicle.status = VehicleStatus.AVAILABLE
            else:
                vehicle.status = VehicleStatus.BUSY
            self.store.update_vehicle(vehicle)

        return trip.to_dict()

    def update_authenticated_driver_trip_status(
        self, user: User, payload: Dict[str, object]
    ) -> Dict[str, object]:
        """Advance the active trip for the current driver."""
        driver = self._get_driver_for_user(user)
        trip = self._find_active_trip_for_driver(driver.id)
        if trip is None:
            raise NotFoundError("no active trip was found for this driver")
        return self.update_trip_status(trip.id, payload)

    def seed_demo_data(self) -> Dict[str, object]:
        """Create a small demo dataset."""
        seeds = [
            ("Central Sedan", VehicleType.CAR, "Alicia Tan", "+65-90000001", 1.29027, 103.851959),
            ("East Rider", VehicleType.MOTORCYCLE, "Bharat Singh", "+65-90000002", 1.352083, 103.819836),
            ("City Bike", VehicleType.BICYCLE, "Chloe Lim", "+65-90000003", 1.300000, 103.840000),
        ]

        existing_vehicles = self.store.list_vehicles()
        existing_drivers = self.store.list_drivers()
        if existing_vehicles or existing_drivers:
            for driver in existing_drivers:
                user_email = f"{driver.name.lower().replace(' ', '.')}@driver.local"
                if not self.store.get_user_by_email(user_email):
                    self.store.add_user(
                        User(
                            email=user_email,
                            password_hash=self._hash_password("secret123"),
                            role=UserRole.DRIVER,
                            display_name=driver.name,
                            driver_id=driver.id,
                        )
                    )
                if self.store.get_location(driver.id) is None:
                    vehicle = self.store.get_vehicle(driver.assigned_vehicle_id)
                    if vehicle:
                        seed_coordinates = {
                            "car": (1.29027, 103.851959),
                            "motorcycle": (1.352083, 103.819836),
                            "bicycle": (1.300000, 103.840000),
                        }
                        latitude, longitude = seed_coordinates.get(vehicle.vehicle_type.value, (1.300000, 103.840000))
                        self.store.save_location(
                            LocationUpdate(
                                driver_id=driver.id,
                                latitude=latitude,
                                longitude=longitude,
                                accuracy_meters=5.0,
                            )
                        )
            return {
                "vehicles": self.list_vehicles(),
                "drivers": self.list_drivers(),
            }

        for label, vehicle_type, driver_name, phone, latitude, longitude in seeds:
            vehicle = Vehicle(label=label, vehicle_type=vehicle_type)
            self.store.add_vehicle(vehicle)
            driver = Driver(
                name=driver_name,
                phone=phone,
                assigned_vehicle_id=vehicle.id,
                eligible_vehicle_types=[vehicle_type],
                availability=DriverAvailability.ONLINE,
            )
            self.store.add_driver(driver)
            user_email = f"{driver_name.lower().replace(' ', '.')}@driver.local"
            if not self.store.get_user_by_email(user_email):
                self.store.add_user(
                    User(
                        email=user_email,
                        password_hash=self._hash_password("secret123"),
                        role=UserRole.DRIVER,
                        display_name=driver_name,
                        driver_id=driver.id,
                    )
                )
            self.store.save_location(
                LocationUpdate(
                    driver_id=driver.id,
                    latitude=latitude,
                    longitude=longitude,
                    accuracy_meters=5.0,
                )
            )

        return {
            "vehicles": self.list_vehicles(),
            "drivers": self.list_drivers(),
        }

    def require_role(self, user: User, allowed_roles: List[UserRole]) -> None:
        """Ensure a user has one of the permitted roles."""
        if user.role not in allowed_roles:
            allowed = ", ".join(role.value for role in allowed_roles)
            raise AuthorizationError(f"user role {user.role.value} is not allowed; expected one of: {allowed}")

    def _dispatch_booking(self, booking: Booking) -> Trip:
        eligible = self._collect_dispatch_candidates(booking)
        if not eligible:
            raise DispatchError("no eligible vehicle is currently available")

        eligible.sort(key=lambda item: item[0])
        _, driver, vehicle = eligible[0]
        vehicle.status = VehicleStatus.BUSY
        self.store.update_vehicle(vehicle)

        trip = Trip(
            booking_id=booking.id,
            driver_id=driver.id,
            vehicle_id=vehicle.id,
            status=BookingStatus.ASSIGNED,
        )
        self.store.add_trip(trip)
        self.store.add_trip_event(TripEvent(trip_id=trip.id, status=BookingStatus.ASSIGNED, created_at=trip.created_at))
        return trip

    def _collect_dispatch_candidates(
        self, booking: Booking, exclude_driver_id: Optional[str] = None
    ) -> List[tuple[float, Driver, Vehicle]]:
        eligible: List[tuple[float, Driver, Vehicle]] = []
        for driver in self.store.list_drivers():
            if exclude_driver_id and driver.id == exclude_driver_id:
                continue
            vehicle = self.store.get_vehicle(driver.assigned_vehicle_id)
            if vehicle is None:
                continue
            if driver.availability != DriverAvailability.ONLINE:
                continue
            if vehicle.status != VehicleStatus.AVAILABLE:
                continue
            if booking.vehicle_type not in driver.eligible_vehicle_types:
                continue
            location = self.store.get_location(driver.id)
            if location is None:
                continue
            distance = haversine_km(
                booking.pickup_latitude,
                booking.pickup_longitude,
                location.latitude,
                location.longitude,
            )
            eligible.append((distance, driver, vehicle))
        eligible.sort(key=lambda item: item[0])
        return eligible

    def _evaluate_operational_alerts(
        self,
        booking: Booking,
        trip: Trip,
        location: LocationUpdate,
        previous_location: Optional[LocationUpdate],
    ) -> None:
        pickup_distance = haversine_km(
            booking.pickup_latitude,
            booking.pickup_longitude,
            location.latitude,
            location.longitude,
        )
        dropoff_distance = haversine_km(
            booking.dropoff_latitude,
            booking.dropoff_longitude,
            location.latitude,
            location.longitude,
        )

        if trip.status in {BookingStatus.ASSIGNED, BookingStatus.DRIVER_EN_ROUTE}:
            if pickup_distance <= PICKUP_GEOFENCE_RADIUS_KM:
                self._ensure_alert(
                    alert_type="pickup_geofence_entered",
                    level=AlertLevel.INFO,
                    message=f"Driver entered the pickup geofence for booking {booking.id[-8:]}.",
                    booking_id=booking.id,
                    trip_id=trip.id,
                    driver_id=trip.driver_id,
                )

        if trip.status == BookingStatus.IN_PROGRESS:
            if dropoff_distance <= DROPOFF_GEOFENCE_RADIUS_KM:
                self._ensure_alert(
                    alert_type="dropoff_geofence_entered",
                    level=AlertLevel.INFO,
                    message=f"Driver entered the dropoff geofence for booking {booking.id[-8:]}.",
                    booking_id=booking.id,
                    trip_id=trip.id,
                    driver_id=trip.driver_id,
                )

            deviation_km = point_to_path_distance_km(
                location.latitude,
                location.longitude,
                booking.pickup_latitude,
                booking.pickup_longitude,
                booking.dropoff_latitude,
                booking.dropoff_longitude,
            )
            if deviation_km > ROUTE_DEVIATION_THRESHOLD_KM:
                self._ensure_alert(
                    alert_type="route_deviation",
                    level=AlertLevel.WARNING,
                    message=f"Driver appears off the expected route by {round(deviation_km, 2)} km.",
                    booking_id=booking.id,
                    trip_id=trip.id,
                    driver_id=trip.driver_id,
                )

        if previous_location and trip.status in {
            BookingStatus.DRIVER_EN_ROUTE,
            BookingStatus.ARRIVED,
            BookingStatus.IN_PROGRESS,
        }:
            stationary_distance = haversine_km(
                previous_location.latitude,
                previous_location.longitude,
                location.latitude,
                location.longitude,
            )
            elapsed_minutes = iso_duration_minutes(previous_location.timestamp, location.timestamp)
            if (
                elapsed_minutes >= PROLONGED_STOP_MINUTES
                and stationary_distance <= PROLONGED_STOP_DISTANCE_KM
            ):
                self._ensure_alert(
                    alert_type="prolonged_stop",
                    level=AlertLevel.WARNING,
                    message=f"Vehicle has remained nearly stationary for {round(elapsed_minutes)} minutes.",
                    booking_id=booking.id,
                    trip_id=trip.id,
                    driver_id=trip.driver_id,
                )

    def _get_driver(self, driver_id: str) -> Driver:
        driver = self.store.get_driver(driver_id)
        if driver is None:
            raise NotFoundError(f"driver {driver_id} was not found")
        return driver

    def _get_booking(self, booking_id: str) -> Booking:
        booking = self.store.get_booking(booking_id)
        if booking is None:
            raise NotFoundError(f"booking {booking_id} was not found")
        return booking

    def _get_trip(self, trip_id: str) -> Trip:
        trip = self.store.get_trip(trip_id)
        if trip is None:
            raise NotFoundError(f"trip {trip_id} was not found")
        return trip

    def _get_driver_for_user(self, user: User) -> Driver:
        if user.role != UserRole.DRIVER:
            raise AuthorizationError("user is not a driver")
        if not user.driver_id:
            raise ValidationError("driver account is not linked to a driver profile")
        return self._get_driver(user.driver_id)

    def _find_active_trip_for_driver(self, driver_id: str) -> Optional[Trip]:
        active_statuses = {
            BookingStatus.ASSIGNED,
            BookingStatus.DRIVER_EN_ROUTE,
            BookingStatus.ARRIVED,
            BookingStatus.IN_PROGRESS,
        }
        for booking in self.store.list_bookings():
            if not booking.assigned_trip_id:
                continue
            trip = self.store.get_trip(booking.assigned_trip_id)
            if trip and trip.driver_id == driver_id and trip.status in active_statuses:
                return trip
        return None

    def _booking_with_trip(self, booking: Booking) -> Dict[str, object]:
        data = booking.to_dict()
        if booking.assigned_trip_id:
            trip = self.store.get_trip(booking.assigned_trip_id)
            if trip:
                data["trip"] = trip.to_dict()
        data["alerts"] = self.list_booking_alerts(booking.id)
        return data

    def _get_alert(self, alert_id: str) -> Alert:
        alert = self.store.get_alert(alert_id)
        if alert is None:
            raise NotFoundError(f"alert {alert_id} was not found")
        return alert

    def _create_alert(
        self,
        alert_type: str,
        level: AlertLevel,
        message: str,
        booking_id: Optional[str] = None,
        trip_id: Optional[str] = None,
        driver_id: Optional[str] = None,
    ) -> Alert:
        alert = Alert(
            alert_type=alert_type,
            level=level,
            message=message,
            booking_id=booking_id,
            trip_id=trip_id,
            driver_id=driver_id,
        )
        self.store.add_alert(alert)
        return alert

    def _ensure_alert(
        self,
        alert_type: str,
        level: AlertLevel,
        message: str,
        booking_id: Optional[str] = None,
        trip_id: Optional[str] = None,
        driver_id: Optional[str] = None,
    ) -> Alert:
        for alert in self.store.list_alerts():
            if (
                alert.alert_type == alert_type
                and alert.trip_id == trip_id
                and alert.driver_id == driver_id
                and alert.resolved_at is None
            ):
                return alert
        return self._create_alert(alert_type, level, message, booking_id, trip_id, driver_id)

    def _alert_with_context(self, alert: Alert) -> Dict[str, object]:
        data = alert.to_dict()
        if alert.booking_id:
            booking = self.store.get_booking(alert.booking_id)
            data["booking"] = booking.to_dict() if booking else None
        if alert.trip_id:
            trip = self.store.get_trip(alert.trip_id)
            data["trip"] = trip.to_dict() if trip else None
        if alert.driver_id:
            driver = self.store.get_driver(alert.driver_id)
            data["driver"] = driver.to_dict() if driver else None
        return data

    @staticmethod
    def _require_str(payload: Dict[str, object], key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValidationError(f"{key} is required")
        return value.strip()

    @staticmethod
    def _optional_str(payload: Dict[str, object], key: str) -> Optional[str]:
        value = payload.get(key)
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValidationError(f"{key} must be a non-empty string")
        return value.strip()

    @staticmethod
    def _require_float(payload: Dict[str, object], key: str) -> float:
        value = payload.get(key)
        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{key} must be a number") from exc

    @staticmethod
    def _parse_vehicle_type(value: object) -> VehicleType:
        try:
            return VehicleType(str(value))
        except ValueError as exc:
            raise ValidationError("vehicle_type must be car, motorcycle, or bicycle") from exc

    @staticmethod
    def _parse_vehicle_status(value: object) -> VehicleStatus:
        try:
            return VehicleStatus(str(value))
        except ValueError as exc:
            raise ValidationError(
                "status must be available, busy, offline, or maintenance"
            ) from exc

    @staticmethod
    def _parse_availability(value: object) -> DriverAvailability:
        try:
            return DriverAvailability(str(value))
        except ValueError as exc:
            raise ValidationError("availability must be online or offline") from exc

    @staticmethod
    def _parse_booking_status(value: object) -> BookingStatus:
        try:
            return BookingStatus(str(value))
        except ValueError as exc:
            valid = ", ".join(status.value for status in BookingStatus)
            raise ValidationError(f"status must be one of: {valid}") from exc

    @staticmethod
    def _parse_user_role(value: object) -> UserRole:
        try:
            return UserRole(str(value))
        except ValueError as exc:
            valid = ", ".join(role.value for role in UserRole)
            raise ValidationError(f"role must be one of: {valid}") from exc

    @staticmethod
    def _parse_alert_level(value: object) -> AlertLevel:
        try:
            return AlertLevel(str(value))
        except ValueError as exc:
            valid = ", ".join(level.value for level in AlertLevel)
            raise ValidationError(f"level must be one of: {valid}") from exc

    @staticmethod
    def _hash_password(password: str) -> str:
        return hashlib.sha256(password.encode("utf-8")).hexdigest()

    def _optional_driver_id(self, payload: Dict[str, object]) -> Optional[str]:
        driver_id = payload.get("driver_id")
        role = self._parse_user_role(payload.get("role"))
        if role != UserRole.DRIVER:
            return None
        if not isinstance(driver_id, str) or not driver_id.strip():
            raise ValidationError("driver_id is required when role is driver")
        if not self.store.get_driver(driver_id.strip()):
            raise ValidationError("driver_id does not reference an existing driver")
        return driver_id.strip()

    @staticmethod
    def _optional_timestamp(payload: Dict[str, object]) -> str:
        value = payload.get("timestamp")
        if value is None:
            return utc_now()
        if not isinstance(value, str) or not value.strip():
            raise ValidationError("timestamp must be a non-empty string")
        return value.strip()


def haversine_km(
    latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float
) -> float:
    """Compute the great-circle distance between two points."""
    earth_radius_km = 6371.0
    lat_a = math.radians(latitude_a)
    lon_a = math.radians(longitude_a)
    lat_b = math.radians(latitude_b)
    lon_b = math.radians(longitude_b)

    delta_lat = lat_b - lat_a
    delta_lon = lon_b - lon_a
    term = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * earth_radius_km * math.asin(math.sqrt(term))


def iso_duration_minutes(started_at: str, ended_at: str) -> float:
    """Compute the elapsed minutes between two ISO timestamps."""
    from datetime import datetime

    started = datetime.fromisoformat(started_at)
    ended = datetime.fromisoformat(ended_at)
    return max(0.0, (ended - started).total_seconds() / 60.0)


def point_to_path_distance_km(
    point_latitude: float,
    point_longitude: float,
    start_latitude: float,
    start_longitude: float,
    end_latitude: float,
    end_longitude: float,
) -> float:
    """Approximate the minimum distance from a point to a pickup-dropoff path."""
    avg_lat_radians = math.radians((start_latitude + end_latitude + point_latitude) / 3.0)
    km_per_lat = 111.32
    km_per_lon = 111.32 * math.cos(avg_lat_radians)

    ax = start_longitude * km_per_lon
    ay = start_latitude * km_per_lat
    bx = end_longitude * km_per_lon
    by = end_latitude * km_per_lat
    px = point_longitude * km_per_lon
    py = point_latitude * km_per_lat

    abx = bx - ax
    aby = by - ay
    apx = px - ax
    apy = py - ay
    length_squared = abx * abx + aby * aby
    if length_squared == 0:
        return math.sqrt((px - ax) ** 2 + (py - ay) ** 2)

    projection = max(0.0, min(1.0, (apx * abx + apy * aby) / length_squared))
    closest_x = ax + projection * abx
    closest_y = ay + projection * aby
    return math.sqrt((px - closest_x) ** 2 + (py - closest_y) ** 2)

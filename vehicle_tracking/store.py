"""Persistence layer implementations for the vehicle tracking MVP."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Protocol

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
)


class Store(Protocol):
    """Protocol for persistence backends."""

    def add_vehicle(self, vehicle: Vehicle) -> Vehicle:
        ...

    def add_user(self, user: User) -> User:
        ...

    def get_user(self, user_id: str) -> Optional[User]:
        ...

    def get_user_by_email(self, email: str) -> Optional[User]:
        ...

    def add_session(self, session: Session) -> Session:
        ...

    def get_session(self, token: str) -> Optional[Session]:
        ...

    def update_vehicle(self, vehicle: Vehicle) -> Vehicle:
        ...

    def list_vehicles(self) -> List[Vehicle]:
        ...

    def add_driver(self, driver: Driver) -> Driver:
        ...

    def update_driver(self, driver: Driver) -> Driver:
        ...

    def list_drivers(self) -> List[Driver]:
        ...

    def save_location(self, location: LocationUpdate) -> LocationUpdate:
        ...

    def get_location(self, driver_id: str) -> Optional[LocationUpdate]:
        ...

    def list_location_history(
        self, driver_id: str, started_at: Optional[str] = None, ended_at: Optional[str] = None
    ) -> List[LocationUpdate]:
        ...

    def add_booking(self, booking: Booking) -> Booking:
        ...

    def update_booking(self, booking: Booking) -> Booking:
        ...

    def add_trip(self, trip: Trip) -> Trip:
        ...

    def update_trip(self, trip: Trip) -> Trip:
        ...

    def list_bookings(self) -> List[Booking]:
        ...

    def get_vehicle(self, vehicle_id: str) -> Optional[Vehicle]:
        ...

    def get_driver(self, driver_id: str) -> Optional[Driver]:
        ...

    def get_booking(self, booking_id: str) -> Optional[Booking]:
        ...

    def get_trip(self, trip_id: str) -> Optional[Trip]:
        ...

    def add_trip_event(self, event: TripEvent) -> TripEvent:
        ...

    def list_trip_events(self, trip_id: str) -> List[TripEvent]:
        ...

    def add_alert(self, alert: Alert) -> Alert:
        ...

    def update_alert(self, alert: Alert) -> Alert:
        ...

    def list_alerts(self) -> List[Alert]:
        ...

    def get_alert(self, alert_id: str) -> Optional[Alert]:
        ...


class InMemoryStore:
    """Simple in-memory persistence layer used by unit tests."""

    def __init__(self) -> None:
        self.vehicles: Dict[str, Vehicle] = {}
        self.drivers: Dict[str, Driver] = {}
        self.locations: Dict[str, LocationUpdate] = {}
        self.bookings: Dict[str, Booking] = {}
        self.trips: Dict[str, Trip] = {}
        self.users: Dict[str, User] = {}
        self.users_by_email: Dict[str, User] = {}
        self.sessions: Dict[str, Session] = {}
        self.alerts: Dict[str, Alert] = {}
        self.location_history: List[LocationUpdate] = []
        self.trip_events: Dict[str, List[TripEvent]] = {}

    def add_vehicle(self, vehicle: Vehicle) -> Vehicle:
        self.vehicles[vehicle.id] = vehicle
        return vehicle

    def add_user(self, user: User) -> User:
        self.users[user.id] = user
        self.users_by_email[user.email] = user
        return user

    def get_user(self, user_id: str) -> Optional[User]:
        return self.users.get(user_id)

    def get_user_by_email(self, email: str) -> Optional[User]:
        return self.users_by_email.get(email)

    def add_session(self, session: Session) -> Session:
        self.sessions[session.token] = session
        return session

    def get_session(self, token: str) -> Optional[Session]:
        return self.sessions.get(token)

    def update_vehicle(self, vehicle: Vehicle) -> Vehicle:
        self.vehicles[vehicle.id] = vehicle
        return vehicle

    def list_vehicles(self) -> List[Vehicle]:
        return list(self.vehicles.values())

    def add_driver(self, driver: Driver) -> Driver:
        self.drivers[driver.id] = driver
        return driver

    def update_driver(self, driver: Driver) -> Driver:
        self.drivers[driver.id] = driver
        return driver

    def list_drivers(self) -> List[Driver]:
        return list(self.drivers.values())

    def save_location(self, location: LocationUpdate) -> LocationUpdate:
        self.locations[location.driver_id] = location
        self.location_history.append(location)
        return location

    def get_location(self, driver_id: str) -> Optional[LocationUpdate]:
        return self.locations.get(driver_id)

    def list_location_history(
        self, driver_id: str, started_at: Optional[str] = None, ended_at: Optional[str] = None
    ) -> List[LocationUpdate]:
        items = [item for item in self.location_history if item.driver_id == driver_id]
        if started_at is not None:
            items = [item for item in items if item.timestamp >= started_at]
        if ended_at is not None:
            items = [item for item in items if item.timestamp <= ended_at]
        return items

    def add_booking(self, booking: Booking) -> Booking:
        self.bookings[booking.id] = booking
        return booking

    def update_booking(self, booking: Booking) -> Booking:
        self.bookings[booking.id] = booking
        return booking

    def add_trip(self, trip: Trip) -> Trip:
        self.trips[trip.id] = trip
        return trip

    def update_trip(self, trip: Trip) -> Trip:
        self.trips[trip.id] = trip
        return trip

    def list_bookings(self) -> List[Booking]:
        return list(self.bookings.values())

    def get_vehicle(self, vehicle_id: str) -> Optional[Vehicle]:
        return self.vehicles.get(vehicle_id)

    def get_driver(self, driver_id: str) -> Optional[Driver]:
        return self.drivers.get(driver_id)

    def get_booking(self, booking_id: str) -> Optional[Booking]:
        return self.bookings.get(booking_id)

    def get_trip(self, trip_id: str) -> Optional[Trip]:
        return self.trips.get(trip_id)

    def add_trip_event(self, event: TripEvent) -> TripEvent:
        self.trip_events.setdefault(event.trip_id, []).append(event)
        return event

    def list_trip_events(self, trip_id: str) -> List[TripEvent]:
        return list(self.trip_events.get(trip_id, []))

    def add_alert(self, alert: Alert) -> Alert:
        self.alerts[alert.id] = alert
        return alert

    def update_alert(self, alert: Alert) -> Alert:
        self.alerts[alert.id] = alert
        return alert

    def list_alerts(self) -> List[Alert]:
        return list(self.alerts.values())

    def get_alert(self, alert_id: str) -> Optional[Alert]:
        return self.alerts.get(alert_id)


class SQLiteStore:
    """SQLite-backed persistence layer suitable for local MVP development."""

    def __init__(self, database_path: str) -> None:
        self.database_path = database_path
        self._ensure_parent_dir()
        self._initialize_schema()

    def add_vehicle(self, vehicle: Vehicle) -> Vehicle:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO vehicles (id, label, vehicle_type, status, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    vehicle.id,
                    vehicle.label,
                    vehicle.vehicle_type.value,
                    vehicle.status.value,
                    vehicle.created_at,
                ),
            )
        return vehicle

    def add_user(self, user: User) -> User:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO users (id, email, password_hash, role, display_name, driver_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user.id,
                    user.email,
                    user.password_hash,
                    user.role.value,
                    user.display_name,
                    user.driver_id,
                    user.created_at,
                ),
            )
        return user

    def get_user(self, user_id: str) -> Optional[User]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, email, password_hash, role, display_name, driver_id, created_at
                FROM users
                WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
        return self._row_to_user(row) if row else None

    def get_user_by_email(self, email: str) -> Optional[User]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, email, password_hash, role, display_name, driver_id, created_at
                FROM users
                WHERE email = ?
                """,
                (email,),
            ).fetchone()
        return self._row_to_user(row) if row else None

    def add_session(self, session: Session) -> Session:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO sessions (token, user_id, created_at)
                VALUES (?, ?, ?)
                """,
                (session.token, session.user_id, session.created_at),
            )
        return session

    def get_session(self, token: str) -> Optional[Session]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT token, user_id, created_at
                FROM sessions
                WHERE token = ?
                """,
                (token,),
            ).fetchone()
        return self._row_to_session(row) if row else None

    def update_vehicle(self, vehicle: Vehicle) -> Vehicle:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE vehicles
                SET label = ?, vehicle_type = ?, status = ?, created_at = ?
                WHERE id = ?
                """,
                (
                    vehicle.label,
                    vehicle.vehicle_type.value,
                    vehicle.status.value,
                    vehicle.created_at,
                    vehicle.id,
                ),
            )
        return vehicle

    def list_vehicles(self) -> List[Vehicle]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, label, vehicle_type, status, created_at FROM vehicles ORDER BY created_at"
            ).fetchall()
        return [self._row_to_vehicle(row) for row in rows]

    def add_driver(self, driver: Driver) -> Driver:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO drivers (
                    id, name, phone, eligible_vehicle_types, assigned_vehicle_id, availability, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    driver.id,
                    driver.name,
                    driver.phone,
                    json.dumps([item.value for item in driver.eligible_vehicle_types]),
                    driver.assigned_vehicle_id,
                    driver.availability.value,
                    driver.created_at,
                ),
            )
        return driver

    def update_driver(self, driver: Driver) -> Driver:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE drivers
                SET name = ?, phone = ?, eligible_vehicle_types = ?, assigned_vehicle_id = ?,
                    availability = ?, created_at = ?
                WHERE id = ?
                """,
                (
                    driver.name,
                    driver.phone,
                    json.dumps([item.value for item in driver.eligible_vehicle_types]),
                    driver.assigned_vehicle_id,
                    driver.availability.value,
                    driver.created_at,
                    driver.id,
                ),
            )
        return driver

    def list_drivers(self) -> List[Driver]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, name, phone, eligible_vehicle_types, assigned_vehicle_id, availability, created_at
                FROM drivers
                ORDER BY created_at
                """
            ).fetchall()
        return [self._row_to_driver(row) for row in rows]

    def save_location(self, location: LocationUpdate) -> LocationUpdate:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO locations (driver_id, latitude, longitude, accuracy_meters, timestamp)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(driver_id) DO UPDATE SET
                    latitude = excluded.latitude,
                    longitude = excluded.longitude,
                    accuracy_meters = excluded.accuracy_meters,
                    timestamp = excluded.timestamp
                """,
                (
                    location.driver_id,
                    location.latitude,
                    location.longitude,
                    location.accuracy_meters,
                    location.timestamp,
                ),
            )
            connection.execute(
                """
                INSERT INTO location_history (driver_id, latitude, longitude, accuracy_meters, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    location.driver_id,
                    location.latitude,
                    location.longitude,
                    location.accuracy_meters,
                    location.timestamp,
                ),
            )
        return location

    def get_location(self, driver_id: str) -> Optional[LocationUpdate]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT driver_id, latitude, longitude, accuracy_meters, timestamp
                FROM locations
                WHERE driver_id = ?
                """,
                (driver_id,),
            ).fetchone()
        return self._row_to_location(row) if row else None

    def list_location_history(
        self, driver_id: str, started_at: Optional[str] = None, ended_at: Optional[str] = None
    ) -> List[LocationUpdate]:
        query = [
            """
            SELECT driver_id, latitude, longitude, accuracy_meters, timestamp
            FROM location_history
            WHERE driver_id = ?
            """
        ]
        params: List[object] = [driver_id]
        if started_at is not None:
            query.append("AND timestamp >= ?")
            params.append(started_at)
        if ended_at is not None:
            query.append("AND timestamp <= ?")
            params.append(ended_at)
        query.append("ORDER BY timestamp")
        with self._connect() as connection:
            rows = connection.execute(" ".join(query), tuple(params)).fetchall()
        return [self._row_to_location(row) for row in rows]

    def add_booking(self, booking: Booking) -> Booking:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO bookings (
                    id, requester_name, requester_type, requester_user_id, pickup_latitude, pickup_longitude,
                    dropoff_latitude, dropoff_longitude, vehicle_type, notes, scheduled_for,
                    status, assigned_trip_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    booking.id,
                    booking.requester_name,
                    booking.requester_type,
                    booking.requester_user_id,
                    booking.pickup_latitude,
                    booking.pickup_longitude,
                    booking.dropoff_latitude,
                    booking.dropoff_longitude,
                    booking.vehicle_type.value,
                    booking.notes,
                    booking.scheduled_for,
                    booking.status.value,
                    booking.assigned_trip_id,
                    booking.created_at,
                    booking.updated_at,
                ),
            )
        return booking

    def update_booking(self, booking: Booking) -> Booking:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE bookings
                SET requester_name = ?, requester_type = ?, requester_user_id = ?, pickup_latitude = ?, pickup_longitude = ?,
                    dropoff_latitude = ?, dropoff_longitude = ?, vehicle_type = ?, notes = ?,
                    scheduled_for = ?, status = ?, assigned_trip_id = ?, created_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    booking.requester_name,
                    booking.requester_type,
                    booking.requester_user_id,
                    booking.pickup_latitude,
                    booking.pickup_longitude,
                    booking.dropoff_latitude,
                    booking.dropoff_longitude,
                    booking.vehicle_type.value,
                    booking.notes,
                    booking.scheduled_for,
                    booking.status.value,
                    booking.assigned_trip_id,
                    booking.created_at,
                    booking.updated_at,
                    booking.id,
                ),
            )
        return booking

    def add_trip(self, trip: Trip) -> Trip:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO trips (
                    id, booking_id, driver_id, vehicle_id, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trip.id,
                    trip.booking_id,
                    trip.driver_id,
                    trip.vehicle_id,
                    trip.status.value,
                    trip.created_at,
                    trip.updated_at,
                ),
            )
        return trip

    def update_trip(self, trip: Trip) -> Trip:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE trips
                SET booking_id = ?, driver_id = ?, vehicle_id = ?, status = ?, created_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    trip.booking_id,
                    trip.driver_id,
                    trip.vehicle_id,
                    trip.status.value,
                    trip.created_at,
                    trip.updated_at,
                    trip.id,
                ),
            )
        return trip

    def add_trip_event(self, event: TripEvent) -> TripEvent:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO trip_events (id, trip_id, status, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    event.id,
                    event.trip_id,
                    event.status.value,
                    event.created_at,
                ),
            )
        return event

    def list_trip_events(self, trip_id: str) -> List[TripEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, trip_id, status, created_at
                FROM trip_events
                WHERE trip_id = ?
                ORDER BY created_at
                """,
                (trip_id,),
            ).fetchall()
        return [self._row_to_trip_event(row) for row in rows]

    def list_bookings(self) -> List[Booking]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, requester_name, requester_type, requester_user_id, pickup_latitude, pickup_longitude,
                       dropoff_latitude, dropoff_longitude, vehicle_type, notes, scheduled_for,
                       status, assigned_trip_id, created_at, updated_at
                FROM bookings
                ORDER BY created_at
                """
            ).fetchall()
        return [self._row_to_booking(row) for row in rows]

    def get_vehicle(self, vehicle_id: str) -> Optional[Vehicle]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, label, vehicle_type, status, created_at FROM vehicles WHERE id = ?",
                (vehicle_id,),
            ).fetchone()
        return self._row_to_vehicle(row) if row else None

    def get_driver(self, driver_id: str) -> Optional[Driver]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, name, phone, eligible_vehicle_types, assigned_vehicle_id, availability, created_at
                FROM drivers
                WHERE id = ?
                """,
                (driver_id,),
            ).fetchone()
        return self._row_to_driver(row) if row else None

    def get_booking(self, booking_id: str) -> Optional[Booking]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, requester_name, requester_type, requester_user_id, pickup_latitude, pickup_longitude,
                       dropoff_latitude, dropoff_longitude, vehicle_type, notes, scheduled_for,
                       status, assigned_trip_id, created_at, updated_at
                FROM bookings
                WHERE id = ?
                """,
                (booking_id,),
            ).fetchone()
        return self._row_to_booking(row) if row else None

    def get_trip(self, trip_id: str) -> Optional[Trip]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, booking_id, driver_id, vehicle_id, status, created_at, updated_at
                FROM trips
                WHERE id = ?
                """,
                (trip_id,),
            ).fetchone()
        return self._row_to_trip(row) if row else None

    def add_alert(self, alert: Alert) -> Alert:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO alerts (
                    id, alert_type, level, message, booking_id, trip_id, driver_id, resolved_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert.id,
                    alert.alert_type,
                    alert.level.value,
                    alert.message,
                    alert.booking_id,
                    alert.trip_id,
                    alert.driver_id,
                    alert.resolved_at,
                    alert.created_at,
                ),
            )
        return alert

    def update_alert(self, alert: Alert) -> Alert:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE alerts
                SET alert_type = ?, level = ?, message = ?, booking_id = ?, trip_id = ?,
                    driver_id = ?, resolved_at = ?, created_at = ?
                WHERE id = ?
                """,
                (
                    alert.alert_type,
                    alert.level.value,
                    alert.message,
                    alert.booking_id,
                    alert.trip_id,
                    alert.driver_id,
                    alert.resolved_at,
                    alert.created_at,
                    alert.id,
                ),
            )
        return alert

    def list_alerts(self) -> List[Alert]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, alert_type, level, message, booking_id, trip_id, driver_id, resolved_at, created_at
                FROM alerts
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [self._row_to_alert(row) for row in rows]

    def get_alert(self, alert_id: str) -> Optional[Alert]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, alert_type, level, message, booking_id, trip_id, driver_id, resolved_at, created_at
                FROM alerts
                WHERE id = ?
                """,
                (alert_id,),
            ).fetchone()
        return self._row_to_alert(row) if row else None

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _ensure_parent_dir(self) -> None:
        parent = Path(self.database_path).expanduser().resolve().parent
        parent.mkdir(parents=True, exist_ok=True)

    def _initialize_schema(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                PRAGMA foreign_keys = ON;

                CREATE TABLE IF NOT EXISTS vehicles (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    vehicle_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    driver_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS drivers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    eligible_vehicle_types TEXT NOT NULL,
                    assigned_vehicle_id TEXT NOT NULL,
                    availability TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (assigned_vehicle_id) REFERENCES vehicles(id)
                );

                CREATE TABLE IF NOT EXISTS locations (
                    driver_id TEXT PRIMARY KEY,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    accuracy_meters REAL NOT NULL,
                    timestamp TEXT NOT NULL,
                    FOREIGN KEY (driver_id) REFERENCES drivers(id)
                );

                CREATE TABLE IF NOT EXISTS location_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    driver_id TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    accuracy_meters REAL NOT NULL,
                    timestamp TEXT NOT NULL,
                    FOREIGN KEY (driver_id) REFERENCES drivers(id)
                );

                CREATE TABLE IF NOT EXISTS bookings (
                    id TEXT PRIMARY KEY,
                    requester_name TEXT NOT NULL,
                    requester_type TEXT NOT NULL,
                    requester_user_id TEXT,
                    pickup_latitude REAL NOT NULL,
                    pickup_longitude REAL NOT NULL,
                    dropoff_latitude REAL NOT NULL,
                    dropoff_longitude REAL NOT NULL,
                    vehicle_type TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    scheduled_for TEXT,
                    status TEXT NOT NULL,
                    assigned_trip_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS trips (
                    id TEXT PRIMARY KEY,
                    booking_id TEXT NOT NULL,
                    driver_id TEXT NOT NULL,
                    vehicle_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (booking_id) REFERENCES bookings(id),
                    FOREIGN KEY (driver_id) REFERENCES drivers(id),
                    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id)
                );

                CREATE TABLE IF NOT EXISTS trip_events (
                    id TEXT PRIMARY KEY,
                    trip_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (trip_id) REFERENCES trips(id)
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    alert_type TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    booking_id TEXT,
                    trip_id TEXT,
                    driver_id TEXT,
                    resolved_at TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(users)").fetchall()
            }
            if "driver_id" not in columns:
                connection.execute("ALTER TABLE users ADD COLUMN driver_id TEXT")
            booking_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(bookings)").fetchall()
            }
            if "requester_user_id" not in booking_columns:
                connection.execute("ALTER TABLE bookings ADD COLUMN requester_user_id TEXT")

    @staticmethod
    def _row_to_vehicle(row: sqlite3.Row) -> Vehicle:
        return Vehicle(
            id=row["id"],
            label=row["label"],
            vehicle_type=VehicleType(row["vehicle_type"]),
            status=VehicleStatus(row["status"]),
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> User:
        return User(
            id=row["id"],
            email=row["email"],
            password_hash=row["password_hash"],
            role=UserRole(row["role"]),
            display_name=row["display_name"],
            driver_id=row["driver_id"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> Session:
        return Session(
            token=row["token"],
            user_id=row["user_id"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_driver(row: sqlite3.Row) -> Driver:
        return Driver(
            id=row["id"],
            name=row["name"],
            phone=row["phone"],
            eligible_vehicle_types=[
                VehicleType(item) for item in json.loads(row["eligible_vehicle_types"])
            ],
            assigned_vehicle_id=row["assigned_vehicle_id"],
            availability=DriverAvailability(row["availability"]),
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_location(row: sqlite3.Row) -> LocationUpdate:
        return LocationUpdate(
            driver_id=row["driver_id"],
            latitude=row["latitude"],
            longitude=row["longitude"],
            accuracy_meters=row["accuracy_meters"],
            timestamp=row["timestamp"],
        )

    @staticmethod
    def _row_to_booking(row: sqlite3.Row) -> Booking:
        return Booking(
            id=row["id"],
            requester_name=row["requester_name"],
            requester_type=row["requester_type"],
            requester_user_id=row["requester_user_id"],
            pickup_latitude=row["pickup_latitude"],
            pickup_longitude=row["pickup_longitude"],
            dropoff_latitude=row["dropoff_latitude"],
            dropoff_longitude=row["dropoff_longitude"],
            vehicle_type=VehicleType(row["vehicle_type"]),
            notes=row["notes"],
            scheduled_for=row["scheduled_for"],
            status=BookingStatus(row["status"]),
            assigned_trip_id=row["assigned_trip_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_trip(row: sqlite3.Row) -> Trip:
        return Trip(
            id=row["id"],
            booking_id=row["booking_id"],
            driver_id=row["driver_id"],
            vehicle_id=row["vehicle_id"],
            status=BookingStatus(row["status"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_alert(row: sqlite3.Row) -> Alert:
        return Alert(
            id=row["id"],
            alert_type=row["alert_type"],
            level=AlertLevel(row["level"]),
            message=row["message"],
            booking_id=row["booking_id"],
            trip_id=row["trip_id"],
            driver_id=row["driver_id"],
            resolved_at=row["resolved_at"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_trip_event(row: sqlite3.Row) -> TripEvent:
        return TripEvent(
            id=row["id"],
            trip_id=row["trip_id"],
            status=BookingStatus(row["status"]),
            created_at=row["created_at"],
        )


def build_default_store(database_path: Optional[str] = None) -> SQLiteStore:
    """Create the default persistent store."""
    target = database_path or "data/vehicle_tracking.db"
    return SQLiteStore(target)

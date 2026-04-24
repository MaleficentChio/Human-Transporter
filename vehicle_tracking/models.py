"""Domain models for the vehicle tracking MVP."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional
from uuid import uuid4


def utc_now() -> str:
    """Return an ISO8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    """Create a simple prefixed identifier."""
    return f"{prefix}_{uuid4().hex[:12]}"


class VehicleType(str, Enum):
    """Supported vehicle types."""

    CAR = "car"
    MOTORCYCLE = "motorcycle"
    BICYCLE = "bicycle"


class VehicleStatus(str, Enum):
    """Operational vehicle state."""

    AVAILABLE = "available"
    BUSY = "busy"
    OFFLINE = "offline"
    MAINTENANCE = "maintenance"


class DriverAvailability(str, Enum):
    """Driver availability state."""

    ONLINE = "online"
    OFFLINE = "offline"


class BookingStatus(str, Enum):
    """Booking lifecycle state."""

    REQUESTED = "requested"
    ASSIGNED = "assigned"
    DRIVER_EN_ROUTE = "driver_en_route"
    ARRIVED = "arrived"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class UserRole(str, Enum):
    """Supported application roles."""

    DRIVER = "driver"
    VEHICLE_USER = "vehicle_user"
    FLEET_COMMANDER = "fleet_commander"


class AlertLevel(str, Enum):
    """Alert priority level."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class Vehicle:
    """Vehicle record."""

    vehicle_type: VehicleType
    label: str
    status: VehicleStatus = VehicleStatus.AVAILABLE
    id: str = field(default_factory=lambda: new_id("veh"))
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model."""
        data = asdict(self)
        data["vehicle_type"] = self.vehicle_type.value
        data["status"] = self.status.value
        return data


@dataclass
class Driver:
    """Driver record."""

    name: str
    phone: str
    eligible_vehicle_types: list[VehicleType]
    assigned_vehicle_id: str
    availability: DriverAvailability = DriverAvailability.OFFLINE
    id: str = field(default_factory=lambda: new_id("drv"))
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model."""
        data = asdict(self)
        data["eligible_vehicle_types"] = [
            vehicle_type.value for vehicle_type in self.eligible_vehicle_types
        ]
        data["availability"] = self.availability.value
        return data


@dataclass
class User:
    """Authenticated application user."""

    email: str
    password_hash: str
    role: UserRole
    display_name: str
    driver_id: Optional[str] = None
    id: str = field(default_factory=lambda: new_id("usr"))
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model without secret fields."""
        return {
            "id": self.id,
            "email": self.email,
            "role": self.role.value,
            "display_name": self.display_name,
            "driver_id": self.driver_id,
            "created_at": self.created_at,
        }


@dataclass
class Session:
    """Authenticated API session."""

    user_id: str
    token: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model."""
        return asdict(self)


@dataclass
class LocationUpdate:
    """Latest known driver location."""

    driver_id: str
    latitude: float
    longitude: float
    accuracy_meters: float
    timestamp: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model."""
        return asdict(self)


@dataclass
class Trip:
    """Trip assignment and lifecycle record."""

    booking_id: str
    driver_id: str
    vehicle_id: str
    status: BookingStatus = BookingStatus.ASSIGNED
    id: str = field(default_factory=lambda: new_id("trip"))
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model."""
        data = asdict(self)
        data["status"] = self.status.value
        return data


@dataclass
class Booking:
    """Vehicle request created by a vehicle user."""

    requester_name: str
    requester_type: str
    pickup_latitude: float
    pickup_longitude: float
    dropoff_latitude: float
    dropoff_longitude: float
    vehicle_type: VehicleType
    requester_user_id: Optional[str] = None
    notes: str = ""
    scheduled_for: Optional[str] = None
    status: BookingStatus = BookingStatus.REQUESTED
    id: str = field(default_factory=lambda: new_id("bok"))
    assigned_trip_id: Optional[str] = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model."""
        data = asdict(self)
        data["vehicle_type"] = self.vehicle_type.value
        data["status"] = self.status.value
        return data


@dataclass
class Alert:
    """Operational alert tied to a driver, trip, or booking."""

    alert_type: str
    level: AlertLevel
    message: str
    booking_id: Optional[str] = None
    trip_id: Optional[str] = None
    driver_id: Optional[str] = None
    resolved_at: Optional[str] = None
    id: str = field(default_factory=lambda: new_id("alt"))
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model."""
        data = asdict(self)
        data["level"] = self.level.value
        return data


@dataclass
class TripEvent:
    """Historical status event for a trip."""

    trip_id: str
    status: BookingStatus
    id: str = field(default_factory=lambda: new_id("tev"))
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the model."""
        data = asdict(self)
        data["status"] = self.status.value
        return data

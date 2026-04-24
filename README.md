# Singapore Vehicle Tracking MVP

This repository now contains a first working backend slice for the vehicle tracking MVP planned for Singapore.

## What is implemented

- JSON HTTP API using Python standard library only
- SQLite-backed persistent storage for vehicles, drivers, bookings, trips, and live locations
- persistent users and session-based authentication
- role-aware route protection for `driver`, `vehicle_user`, and `fleet_commander`
- Grab Maps integration for style, tile proxying, and booking route retrieval with Bearer API-key auth
- driver workflow with driver-linked logins, availability control, location updates, and trip actions
- vehicle user workflow with self-owned bookings, history, live route view, and booking-linked alerts
- commander alerts panel with resolve actions
- driver issue and SOS reporting with persisted operational alerts
- postal-code booking entry backed by [LatestPostalCode.csv](/Users/audrey/Documents/AI_Personal/new_subfolder/LatestPostalCode.csv)
- supported vehicle types: `car`, `motorcycle`, `bicycle`
- auto-assignment of the nearest eligible available driver
- fleet commander manual reassignment and booking cancellation controls
- trip history and commander replay based on recorded driver locations and trip status events
- operational alerts generated from trip movement, including pickup/dropoff geofences, prolonged stops, and route deviation
- commander alert filtering plus driver and vehicle-user trip timelines built from recorded trip history
- commander fleet registry management for creating vehicles and drivers
- vehicle-user self-service booking cancellation
- trip lifecycle updates
- demo data seeding for local testing
- unit tests for core dispatch and persistence flows

## Run locally

```bash
python3 main.py
```

The local server starts on `http://127.0.0.1:8000`.
By default it stores data in `data/vehicle_tracking.db`.
Grab credentials are loaded from `.env.local`.
The current setup follows [SKILL.md](/Users/audrey/Documents/AI_Personal/new_subfolder/SKILL.md): style and routing use `Authorization: Bearer <API_KEY>`.

To override the database path:

```bash
VEHICLE_TRACKING_DB=/tmp/vehicle_tracking.db python3 main.py
```

## Useful endpoints

- `GET /health`
- `GET /app/commander`
- `GET /app/driver`
- `GET /app/user`
- `GET /grab/style.json`
- `GET /grab/raw/...`
- `GET /postal-codes/{postal_code}`
- `POST /auth/register`
- `POST /auth/login`
- `POST /seed`
- `GET /vehicles`
- `POST /vehicles`
- `GET /drivers`
- `POST /drivers`
- `POST /drivers/{driver_id}/availability`
- `POST /drivers/{driver_id}/location`
- `POST /bookings`
- `GET /bookings`
- `GET /bookings/{booking_id}`
- `GET /bookings/{booking_id}/candidates`
- `POST /bookings/{booking_id}/reassign`
- `POST /bookings/{booking_id}/cancel`
- `GET /grab/bookings/{booking_id}/route`
- `GET /trips/{trip_id}/history`
- `GET /dashboard/summary`
- `GET /dashboard/live-map`
- `GET /alerts`
- `POST /alerts/{alert_id}/resolve`
- `GET /driver/me`
- `POST /driver/me/availability`
- `POST /driver/me/location`
- `POST /driver/me/trip/status`
- `POST /driver/me/issue`
- `GET /user/me`
- `GET /user/me/bookings`
- `POST /user/me/bookings`
- `POST /user/me/bookings/{booking_id}/cancel`
- `POST /trips/{trip_id}/status`

## Example flow

Register a fleet commander:

```bash
curl -X POST http://127.0.0.1:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "ops@example.com",
    "password": "secret123",
    "role": "fleet_commander",
    "display_name": "Ops Commander"
  }'
```

Log in and keep the returned token:

```bash
curl -X POST http://127.0.0.1:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "email": "ops@example.com",
    "password": "secret123"
  }'
```

Seed demo data using `X-Auth-Token`:

```bash
curl -X POST http://127.0.0.1:8000/seed \
  -H "X-Auth-Token: <token>"
```

Open the Fleet Commander console in a browser:

```text
http://127.0.0.1:8000/app/commander
```

The commander console now renders a live Grab-backed map, plots seeded fleet positions, can draw the selected booking route, and shows an alerts queue for operational follow-up.

Open the Driver console in a browser:

```text
http://127.0.0.1:8000/app/driver
```

After seeding, demo driver accounts are created automatically with password `secret123`, for example:

- `alicia.tan@driver.local`
- `bharat.singh@driver.local`
- `chloe.lim@driver.local`

The driver console also auto-recovers if the demo driver has not been seeded yet: it will create or log in the default commander, run `/seed`, backfill the demo driver login if needed, and retry the driver login. Expired saved driver tokens are cleared automatically.

Open the Vehicle User console in a browser:

```text
http://127.0.0.1:8000/app/user
```

Vehicle users can self-register from the UI, create bookings, review only their own booking history, and draw their assigned Grab route on the map.

Drivers can now raise issue or SOS alerts from their console, commanders can review and resolve those alerts, and vehicle users can see alerts tied to their own bookings.

Booking forms now accept Singapore postal codes instead of raw latitude/longitude. The app resolves coordinates from [LatestPostalCode.csv](/Users/audrey/Documents/AI_Personal/new_subfolder/LatestPostalCode.csv) before creating the booking.

Create a booking:

```bash
curl -X POST http://127.0.0.1:8000/bookings \
  -H "Content-Type: application/json" \
  -H "X-Auth-Token: <token>" \
  -d '{
    "requester_name": "Jamie",
    "requester_type": "customer",
    "pickup_latitude": 1.2910,
    "pickup_longitude": 103.8520,
    "dropoff_latitude": 1.3050,
    "dropoff_longitude": 103.8310,
    "vehicle_type": "car"
  }'
```

Advance a trip:

```bash
curl -X POST http://127.0.0.1:8000/trips/<trip_id>/status \
  -H "Content-Type: application/json" \
  -H "X-Auth-Token: <token>" \
  -d '{"status":"driver_en_route"}'
```

## Notes

- This is intentionally dependency-light so it can run in the current workspace without external package installation.
- SQLite is used as the current persistent store to keep the MVP runnable with standard library tools only.
- The next natural step is to replace SQLite with PostgreSQL and move the JSON API to FastAPI or another production web framework once dependency installation is available.

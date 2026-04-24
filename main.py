"""Entry point for the Singapore vehicle tracking MVP backend."""

from vehicle_tracking.api import run_server


def main() -> None:
    """Run the local development server."""
    run_server()


if __name__ == "__main__":
    main()

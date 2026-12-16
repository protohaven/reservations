"""Run the reservation system with waitress."""

import os

from waitress import serve  # type: ignore[import-untyped]

from .app import create_app
from .config import get_config
from .scheduler import start_scheduler

if __name__ == "__main__":
    app = create_app()
    start_scheduler(app)
    host = str(get_config("server/host", "0.0.0.0"))
    port = int(get_config("server/port", 8000))
    threads = int(os.environ.get("WAITRESS_THREADS", "8"))
    serve(app, host=host, port=port, threads=threads)

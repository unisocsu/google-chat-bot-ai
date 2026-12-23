import logging
import os
import sys

# One web worker is intentional: the adaptive polling thread must run only once.
workers = 1
# Provider fallback may take up to ~85 seconds (four 20s attempts plus a 5s pause).
timeout = 120
graceful_timeout = 30
keepalive = 5
bind = "0.0.0.0:" + os.environ.get("PORT", "10000")

# Make hook diagnostics and application stdout/stderr visible in Render logs.
loglevel = "info"
capture_output = True


def post_worker_init(worker):
    # Use Gunicorn's own logger for hook diagnostics.
    worker.log.info("HOOK post_worker_init entered; worker_pid=%s", worker.pid)
    try:
        worker.log.info("HOOK importing Flask app and poller")
        from app import app, start_background_poller

        # Flask's logger must use a normal Python stream handler. Gunicorn's
        # Logger exposes log methods but does not expose a handlers attribute.
        app.logger.handlers = [logging.StreamHandler(sys.stderr)]
        app.logger.setLevel(logging.INFO)
        app.logger.propagate = False
        app.logger.disabled = False

        worker.log.info("HOOK calling start_background_poller")
        start_background_poller()
        worker.log.info("HOOK post_worker_init completed successfully")
    except Exception:
        worker.log.exception("HOOK post_worker_init failed")
        raise

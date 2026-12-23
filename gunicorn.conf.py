import os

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
    # Use Gunicorn's own logger so this diagnostic does not depend on Flask's
    # logger configuration or handler propagation.
    worker.log.info(
        "HOOK post_worker_init entered; worker_pid=%s", worker.pid
    )
    try:
        worker.log.info("HOOK importing app.start_background_poller")
        from app import start_background_poller

        worker.log.info("HOOK calling start_background_poller")
        start_background_poller()
        worker.log.info("HOOK post_worker_init completed successfully")
    except Exception:
        worker.log.exception("HOOK post_worker_init failed")
        raise

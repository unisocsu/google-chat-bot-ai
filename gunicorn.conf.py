import os

# One web worker is intentional: the adaptive polling thread must run only once.
workers = 1
# Provider fallback may take up to ~85 seconds (four 20s attempts plus a 5s pause).
timeout = 120
graceful_timeout = 30
keepalive = 5
bind = "0.0.0.0:" + os.environ.get("PORT", "10000")


def post_worker_init(worker):
    from app import start_background_poller
    start_background_poller()

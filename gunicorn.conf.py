import os

# One web worker is intentional: the adaptive polling thread must run only once.
workers = 1
bind = "0.0.0.0:" + os.environ.get("PORT", "10000")


def post_worker_init(worker):
    from app import start_background_poller
    start_background_poller()

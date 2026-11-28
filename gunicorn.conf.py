import os

bind = f"0.0.0.0:{os.environ.get('PORT', '5050')}"
# SQLite is intentionally kept behind one process. Threads provide concurrency
# without racing the schema migration that runs when the application starts.
workers = 1
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
worker_class = "gthread"
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "60"))
graceful_timeout = 30
keepalive = 5
accesslog = "-"
errorlog = "-"
capture_output = True
worker_tmp_dir = "/tmp"

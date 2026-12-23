from runtime_config import HANDSET_SERVER_HOST, HANDSET_SERVER_PORT

bind = f"{HANDSET_SERVER_HOST}:{HANDSET_SERVER_PORT}"
# Live handset workflows are owned by this process; do not split sessions across workers.
workers = 1
worker_class = "aiohttp.GunicornWebWorker"

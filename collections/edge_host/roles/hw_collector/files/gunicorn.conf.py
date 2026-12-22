import os

bind = f"{os.environ.get('COLLECTOR_BIND', '0.0.0.0')}:{os.environ.get('COLLECTOR_PORT', '5000')}"
workers = 1
threads = 4

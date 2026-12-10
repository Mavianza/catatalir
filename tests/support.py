from contextlib import contextmanager
from threading import Thread

from app import Server
from ledger import Store


@contextmanager
def start_server(database):
    with Server(0, Store(database)) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=2)

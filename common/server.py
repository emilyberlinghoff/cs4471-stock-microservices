"""Run each app in a single threaded WSGI process."""

import logging
import os
import signal

from waitress import create_server


def serve(app, port: int, registration=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    server = create_server(app, host=os.getenv("BIND_HOST", "127.0.0.1"), port=port, threads=8,
                           max_request_body_size=64 * 1024)

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        if registration is not None:
            registration.start()
        app.logger.info("Listening on port %s", port)
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
        if registration is not None:
            registration.stop()

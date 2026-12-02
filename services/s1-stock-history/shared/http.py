import json
import queue
import threading
import urllib.error
import urllib.request

_slots = threading.BoundedSemaphore(8)


class TransportError(Exception):
    def __init__(self, status=502):
        self.status = status


def request_json(url, *, method="GET", payload=None, timeout=10):
    if not _slots.acquire(blocking=False):
        raise TransportError(503)
    results = queue.Queue(maxsize=1)

    def run():
        try:
            body = None if payload is None else json.dumps(payload).encode()
            req = urllib.request.Request(url, data=body, method=method,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as response:
                raw = response.read(4_000_001)
                if len(raw) > 4_000_000:
                    raise TransportError()
                results.put((True, None if not raw and method == "POST" else json.loads(raw)))
        except urllib.error.URLError as error:
            status = 504 if isinstance(error.reason, TimeoutError) else 502
            results.put((False, TransportError(getattr(error, "code", status))))
        except (TimeoutError,):
            results.put((False, TransportError(504)))
        except Exception:
            results.put((False, TransportError()))
        finally:
            _slots.release()

    threading.Thread(target=run, daemon=True).start()
    try:
        ok, result = results.get(timeout=timeout)
    except queue.Empty:
        raise TransportError(504) from None
    if not ok:
        raise result
    return result


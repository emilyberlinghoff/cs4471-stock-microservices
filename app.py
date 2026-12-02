import os
import threading
import time
from flask import Flask, jsonify, request

app = Flask(__name__)

# Registry in-memory store and thread safety lock
services = {}
services_lock = threading.Lock()
LEASE_TIMEOUT = 10  # Seconds before an unresponsive service is pruned


def prune_inactive_services():
  """Background daemon that cleans up dead microservices."""
  while True:
    time.sleep(2)
    current_time = time.time()
    with services_lock:
      expired = [
          (sid, current_time - info.get("last_seen", current_time))
          for sid, info in list(services.items())
          if current_time - info.get("last_seen", current_time) > LEASE_TIMEOUT
      ]
      for sid, elapsed in expired:
        print(
            f"[AUTO-PRUNE] Dropped dead service '{sid}' (inactive for"
            f" {elapsed:.1f}s)"
        )
        services.pop(sid, None)


# Start the background pruning thread
daemon = threading.Thread(target=prune_inactive_services, daemon=True)
daemon.start()


@app.route("/", methods=["GET"])
def health_check():
  return (
      jsonify({
          "status": "healthy",
          "service": "Service Registry",
          "active_nodes": len(services),
      }),
      200,
  )


@app.route("/register", methods=["POST"])
def register():
  data = request.get_json() or {}
  service_id = data.get("service_id")
  name = data.get("name")
  url = data.get("url")

  if not service_id or not url:
    return jsonify({"error": "Missing service_id or url"}), 400

  with services_lock:
    services[service_id] = {
        "name": name or service_id,
        "url": url,
        "last_seen": time.time(),
    }

  print(f"[REGISTERED] Node {service_id} ({name}) at {url}")
  return (
      jsonify(
          {"message": f"Service {service_id} successfully registered / renewed"}
      ),
      200,
  )


@app.route("/heartbeat", methods=["POST"])
def heartbeat():
  data = request.get_json() or {}
  service_id = data.get("service_id")

  with services_lock:
    if service_id and service_id in services:
      services[service_id]["last_seen"] = time.time()
      print(f"[HEARTBEAT] Lease renewed for {service_id}")
      return jsonify({"status": "heartbeat acknowledged"}), 200
    else:
      print(f"[HEARTBEAT REJECTED] Unknown node '{service_id}'")
      return (
          jsonify({"error": "Service not registered. Register first."}),
          404,
      )


@app.route("/services", methods=["GET"])
def get_services():
  with services_lock:
    return jsonify(services), 200


if __name__ == "__main__":
  port = int(os.environ.get("PORT", 5000))
  print(f"Starting Service Registry on port {port}...")
  app.run(host="0.0.0.0", port=port)
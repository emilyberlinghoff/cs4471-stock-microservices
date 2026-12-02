import os
import time
import threading
import requests

REGISTRY_HOST = os.getenv("REGISTRY_HOST", "host.docker.internal")

REGISTRIES = [
    f"http://{REGISTRY_HOST}:5000",
    f"http://{REGISTRY_HOST}:5002",
]
active_index = 0

def get_active_registry():
    global active_index
    return REGISTRIES[active_index]

def switch_registry():
    global active_index
    active_index = (active_index + 1) % len(REGISTRIES)
    print(f"[FAILOVER] Switched to registry: {REGISTRIES[active_index]}")

def register_service(service_id, name, url):
    payload = {"service_id": service_id, "name": name, "url": url}
    for _ in range(len(REGISTRIES)):
        target = get_active_registry()
        try:
            res = requests.post(f"{target}/register", json=payload, timeout=2)
            if res.status_code == 200:
                print(f"[REGISTRY] Registered {name} successfully on {target}")
                return True
        except requests.exceptions.RequestException:
            switch_registry()
    print("[ERROR] All registries unreachable.")
    return False

def _heartbeat_loop(service_id, name, url):
    global active_index
    payload = {"service_id": service_id, "name": name, "url": url}
    
    while True:
        # If currently on backup (index 1), test if primary (index 0) has recovered
        if active_index != 0:
            try:
                primary_target = REGISTRIES[0]
                res = requests.post(f"{primary_target}/register", json=payload, timeout=2)
                if res.status_code == 200:
                    active_index = 0
                    print(f"[FAILBACK] Primary registry recovered! Re-registered {service_id} on {primary_target}")
            except Exception:
                pass  # Primary is still down, stay on backup

        target = get_active_registry()
        try:
            res = requests.post(f"{target}/register", json=payload, timeout=2)
            if res.status_code != 200:
                switch_registry()
        except requests.exceptions.RequestException:
            switch_registry()
            try:
                fallback_target = get_active_registry()
                requests.post(f"{fallback_target}/register", json=payload, timeout=2)
                print(f"[FAILOVER] Registered {service_id} on {fallback_target}")
            except Exception:
                pass
        
        time.sleep(3)
        
def start_heartbeat(service_id, name="Stock Volatility", url=f"http://{REGISTRY_HOST}:5003"):
    threading.Thread(
        target=_heartbeat_loop, 
        args=(service_id, name, url), 
        daemon=True
    ).start()
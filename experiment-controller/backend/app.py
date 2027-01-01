import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from experiment_service import experiment_service
from monitoring_service import get_latest_result, get_monitoring, read_events
from scenario_service import list_scenarios
from evaluation_service import get_evaluation

HOST = "127.0.0.1"
PORT = 8000


class Handler(BaseHTTPRequestHandler):
    server_version = "InfrastructureFailureLab/1.0"

    def _send(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "http://localhost:5500")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/status":
                self._send(200, {"experiment": experiment_service.status(), "scenarios": list_scenarios()})
            elif path == "/api/monitoring":
                self._send(200, get_monitoring())
            elif path == "/api/experiments/events":
                self._send(200, {"events": read_events(500)})
            elif path == "/api/experiments/results":
                self._send(200, get_latest_result())
            elif path == "/api/experiments/evaluation":
                self._send(200, get_evaluation())
            elif path == "/api/experiments/records":
                self._send(200, {"experiments": get_evaluation()["experiments"]})
            elif path == "/api/health":
                self._send(200, {"status": "ok"})
            else:
                self._send(404, {"error": "Not found"})
        except Exception as exc:
            self._send(503, {"error": str(exc)})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 4096:
                self._send(413, {"error": "Request body too large"})
                return
            payload = json.loads(self.rfile.read(length) or b"{}")
            if path == "/api/experiments/start":
                result = experiment_service.start(payload.get("scenario"), payload.get("duration"))
                self._send(202, {"experiment": result})
            elif path == "/api/experiments/stop":
                self._send(200, experiment_service.stop())
            else:
                self._send(404, {"error": "Not found"})
        except (ValueError, TypeError) as exc:
            self._send(400, {"error": str(exc)})
        except RuntimeError as exc:
            self._send(409, {"error": str(exc)})
        except Exception as exc:
            self._send(500, {"error": str(exc)})

    def log_message(self, fmt, *args):
        print("[controller] " + fmt % args)


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Infrastructure Failure Lab API listening on http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down controller...")
        experiment_service.stop()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

"""Récepteur de webhooks Garnison minimal (bibliothèque standard seulement).

Vérifie la signature HMAC (en-tête X-Garnison-Signature : t=<horodatage>,v1=<hmac>) avec le
secret du client, refuse les messages de plus de 5 minutes, puis affiche le résultat du run.

    GARNISON_WEBHOOK_SECRET=… python recepteur_webhook.py 8799
"""

import hashlib
import hmac
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

SECRET = os.environ["GARNISON_WEBHOOK_SECRET"].encode()
MAX_AGE_S = 300


def valid(signature: str, body: bytes) -> bool:
    parts = dict(p.split("=", 1) for p in signature.split(",") if "=" in p)
    ts, mac = parts.get("t", ""), parts.get("v1", "")
    if not ts.isdigit() or abs(time.time() - int(ts)) > MAX_AGE_S:
        return False
    expected = hmac.new(SECRET, f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, expected)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if not valid(self.headers.get("X-Garnison-Signature", ""), body):
            self.send_response(401)
            self.end_headers()
            print("signature invalide : message ignoré", flush=True)
            return
        self.send_response(204)
        self.end_headers()
        run = json.loads(body)["run"]
        print(
            f"\n=== webhook reçu (signature valide) : run #{run['id']} de {run['agent']} "
            f"→ {run['status']}, {run['costEur']:.4f} €, {run['durationSeconds']} s",
            flush=True,
        )
        print(run["output"] or run["error"], flush=True)

    def log_message(self, *args):  # silence des accès
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
    print(f"en écoute sur :{port}", flush=True)
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()

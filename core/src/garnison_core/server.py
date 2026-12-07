"""Point d'entrée `garnison-server` : migrations puis serveur HTTP."""

from __future__ import annotations

import argparse
import sys

from .settings import ConfigError, Settings


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="garnison-server", description="Plan de contrôle Garnison"
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("migrate", help="Applique les migrations de la base puis s'arrête")
    sub.add_parser("serve", help="Applique les migrations puis lance l'API (par défaut)")
    rec = sub.add_parser(
        "reconcile", help="Lance le réconciliateur (accès au socket Docker requis)"
    )
    rec.add_argument("--interval", type=float, default=2.0, help="Secondes entre deux passages")
    gw = sub.add_parser("gateway", help="Lance la passerelle modèles (détient les clés)")
    gw.add_argument("--port", type=int, default=8750)
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env(require_token=args.command not in ("reconcile", "gateway"))
    except ConfigError as exc:
        print(f"garnison-server : {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    if args.command == "reconcile":
        _reconcile(settings, args.interval)
        return
    if args.command == "gateway":
        import logging

        import uvicorn

        from .gateway import create_gateway

        logging.basicConfig(
            level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s"
        )
        uvicorn.run(create_gateway(settings.database_url), host=settings.host, port=args.port)
        return

    from .migrate import upgrade

    upgrade(settings.database_url)
    if args.command == "migrate":
        print("Migrations appliquées.")
        return

    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, proxy_headers=True)


def _reconcile(settings: Settings, interval: float) -> None:
    import logging
    import signal

    from .db import make_engine, make_sessionmaker
    from .reconciler import DockerBackend, Reconciler

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s"
    )
    stopping = {"v": False}

    def _stop(*_):
        stopping["v"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    engine = make_engine(settings.database_url)
    import os

    Reconciler(
        make_sessionmaker(engine),
        DockerBackend(),
        agent_api_url=os.environ.get("GARNISON_AGENT_API_URL", "http://garnison-api:8740"),
        agent_gateway_url=os.environ.get(
            "GARNISON_AGENT_GATEWAY_URL", "http://garnison-gateway:8750"
        ),
        mcp_config_path=os.environ.get("GARNISON_MCP_CONFIG_FILE") or None,
        mcp_jwks_in_gateway=os.environ.get("GARNISON_MCP_JWKS_IN_GATEWAY", "/cfg/jwks.json"),
        bridge_image=os.environ.get("GARNISON_MCP_BRIDGE_IMAGE", "garnison/mcp-bridge:0.1"),
        mcp_container=os.environ.get("GARNISON_MCP_CONTAINER") or None,
    ).run_forever(interval=interval, stop=lambda: stopping["v"])

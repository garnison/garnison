"""MCP server "messagerie": a demo mailbox.

`send_message` drops a message (and writes it to the container log); `list_messages` reads the
mailbox back. Used to demonstrate human approvals: sending is the typical action you don't let
go out without approval. Messages are kept in memory.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

MAX_BODY = 4000
server = MCPServer(
    "messagerie",
    instructions="Send messages to homelab recipients, and read the mailbox back.",
)
MAILBOX: list[dict[str, str]] = []


@server.tool()
def send_message(to: str, subject: str, body: str) -> str:
    """Send a message to a recipient (name or address)."""
    msg = {
        "id": str(len(MAILBOX) + 1),
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "to": to[:200],
        "subject": subject[:200],
        "body": body[:MAX_BODY],
    }
    MAILBOX.append(msg)
    print(f"MESSAGE #{msg['id']} SENT to {msg['to']}: {msg['subject']}", flush=True)
    return f"Message #{msg['id']} sent to {msg['to']}."


@server.tool()
def list_messages(limit: int = 10) -> str:
    """The latest sent messages (newest first)."""
    items = MAILBOX[-max(1, min(limit, 100)) :][::-1]
    if not items:
        return "Mailbox empty."
    return "\n\n".join(
        f"#{m['id']} {m['at']} → {m['to']}\nSubject: {m['subject']}\n{m['body']}" for m in items
    )


def main() -> None:
    hosts = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "localhost:*").split(",") if h]
    server.run(
        "streamable-http",
        host=os.environ.get("MCP_HOST", "0.0.0.0"),
        port=int(os.environ.get("MCP_PORT", "8000")),
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=hosts
        ),
    )


if __name__ == "__main__":
    main()

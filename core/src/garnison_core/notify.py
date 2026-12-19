"""Notifications des approbations : ntfy, Telegram, Slack et webhook JSON.

Tout se configure dans l'environnement du serveur (aucun canal par défaut) :

- `GARNISON_NOTIFY_NTFY_URL` (ex. https://ntfy.sh/mon-sujet), `GARNISON_NOTIFY_NTFY_TOKEN` ;
- `GARNISON_NOTIFY_TELEGRAM_TOKEN` + `GARNISON_NOTIFY_TELEGRAM_CHAT_ID` : message avec boutons
  Approuver / Refuser. Le serveur interroge Telegram (long polling) : rien à exposer sur
  Internet. Seul le chat configuré décide, et `GARNISON_NOTIFY_TELEGRAM_USERS` (identifiants
  séparés par des virgules) peut restreindre à certaines personnes. Boutons désactivables
  avec `GARNISON_NOTIFY_TELEGRAM_BUTTONS=false` ;
- `GARNISON_NOTIFY_SLACK_WEBHOOK_URL` (incoming webhook) ;
- `GARNISON_APPROVAL_WEBHOOK_URL` : POST JSON `approval.requested` / `approval.decided`.

`GARNISON_PUBLIC_URL` ajoute un lien vers la page Approbations du tableau de bord.
`GARNISON_NOTIFY_ARGUMENTS=false` retire les arguments des messages (ils partent chez un tiers ;
les secrets connus y sont de toute façon masqués).

Les envois passent par un seul fil d'exécution : l'ordre est garanti (la mise à jour d'un
message Telegram suit sa création) et une demande n'attend jamais un canal lent ou en panne.
"""

from __future__ import annotations

import html
import json
import logging
import os
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import Executor, ThreadPoolExecutor
from datetime import datetime
from typing import Any

from .i18n import default_lang, tr

log = logging.getLogger("garnison.notify")

ARGS_LIMIT = 1200
TELEGRAM_API = "https://api.telegram.org"
CALLBACK_PREFIX = "gsn"

# post(url, json_body=None, headers=None, timeout=10) → (code HTTP, corps JSON ou None)
Post = Callable[..., tuple[int, Any]]


def _http_post(
    url: str,
    json_body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10,
) -> tuple[int, Any]:
    import httpx2

    r = httpx2.post(url, json=json_body, headers=headers, timeout=timeout)
    try:
        body = r.json()
    except ValueError:
        body = None
    return r.status_code, body


def _flag(env: Mapping[str, str], name: str, default: bool = True) -> bool:
    v = env.get(name, "").strip().lower()
    return default if not v else v not in ("0", "false", "no", "non", "off")


class _Inline(Executor):
    """Exécution immédiate (tests)."""

    def submit(self, fn, /, *args, **kwargs):  # type: ignore[override]
        fn(*args, **kwargs)


class Notifier:
    def __init__(
        self,
        env: Mapping[str, str] | None = None,
        post: Post | None = None,
        executor: Executor | None = None,
    ):
        env = os.environ if env is None else env
        self.post = post or _http_post
        self.injected = post is not None  # tests : ne pas remplacer par la configuration
        self.public_url = env.get("GARNISON_PUBLIC_URL", "").strip().rstrip("/")
        self.with_args = _flag(env, "GARNISON_NOTIFY_ARGUMENTS")
        self.ntfy_url = env.get("GARNISON_NOTIFY_NTFY_URL", "").strip()
        self.ntfy_token = env.get("GARNISON_NOTIFY_NTFY_TOKEN", "").strip()
        self.tg_token = env.get("GARNISON_NOTIFY_TELEGRAM_TOKEN", "").strip()
        self.tg_chat = env.get("GARNISON_NOTIFY_TELEGRAM_CHAT_ID", "").strip()
        self.tg_buttons = _flag(env, "GARNISON_NOTIFY_TELEGRAM_BUTTONS")
        users = env.get("GARNISON_NOTIFY_TELEGRAM_USERS", "")
        self.tg_users = {u.strip() for u in users.split(",") if u.strip()}
        self.slack_url = env.get("GARNISON_NOTIFY_SLACK_WEBHOOK_URL", "").strip()
        self.webhook_url = env.get("GARNISON_APPROVAL_WEBHOOK_URL", "").strip()
        self._executor = executor
        try:
            from zoneinfo import ZoneInfo

            self.tz = ZoneInfo(env.get("GARNISON_TIMEZONE", "") or "UTC")
        except (KeyError, ValueError):
            self.tz = None
        self._tg_messages: dict[int, int] = {}  # approbation → message Telegram
        self._lock = threading.Lock()

    # --- état ----------------------------------------------------------------------------
    @property
    def telegram(self) -> bool:
        return bool(self.tg_token and self.tg_chat)

    @property
    def enabled(self) -> bool:
        return bool(self.ntfy_url or self.telegram or self.slack_url or self.webhook_url)

    def channels(self) -> list[str]:
        out = []
        if self.ntfy_url:
            out.append("ntfy")
        if self.telegram:
            out.append("telegram")
        if self.slack_url:
            out.append("slack")
        if self.webhook_url:
            out.append("webhook")
        return out

    def _submit(self, fn: Callable[..., None], *args: Any) -> None:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="notify")
        self._executor.submit(self._safe, fn, *args)

    @staticmethod
    def _safe(fn: Callable[..., None], *args: Any) -> None:
        try:
            fn(*args)
        except Exception as exc:  # noqa: BLE001 : un canal en panne ne casse rien
            log.warning("notification not sent (%s): %s", getattr(fn, "__name__", fn), exc)

    # --- textes --------------------------------------------------------------------------
    def dashboard_link(self) -> str | None:
        return f"{self.public_url}/ui/approbations" if self.public_url else None

    def _args_text(self, a: dict[str, Any]) -> str | None:
        if not self.with_args or not a.get("arguments"):
            return None
        text = json.dumps(a["arguments"], ensure_ascii=False, indent=2)
        return text if len(text) <= ARGS_LIMIT else text[:ARGS_LIMIT] + tr("\n… (tronqué)")

    def _expires(self, a: dict[str, Any]) -> str:
        try:
            dt = datetime.fromisoformat(a["expiresAt"]).astimezone(self.tz)
        except (KeyError, TypeError, ValueError):
            return "?"
        return dt.strftime("%H:%M")

    @staticmethod
    def status_line(a: dict[str, Any]) -> str:
        who = a.get("decidedBy") or ""
        st = a.get("status")
        if st == "executed":
            return tr("✅ Approuvée par {0}, action exécutée.", who)
        if st == "failed":
            return tr("⚠️ Approuvée par {0}, mais l'exécution a échoué.", who)
        if st == "approved":
            return tr("✅ Approuvée par {0}.", who)
        if st == "denied":
            return tr("⛔ Refusée par {0}.", who)
        if st == "expired":
            return tr("⌛ Expirée sans réponse : refusée par défaut.")
        return str(st)

    # --- événements ----------------------------------------------------------------------
    def requested(self, a: dict[str, Any]) -> None:
        if not self.enabled:
            return
        lang = default_lang()
        if self.ntfy_url:
            self._submit(self._ntfy, a, lang)
        if self.telegram:
            self._submit(self._telegram_send, a, lang)
        if self.slack_url:
            self._submit(self._slack, a, lang)
        if self.webhook_url:
            self._submit(self._webhook, "approval.requested", a)

    def decided(self, a: dict[str, Any]) -> None:
        if self.telegram:
            self._submit(self._telegram_edit, a, default_lang())
        if self.webhook_url:
            self._submit(self._webhook, "approval.decided", a)

    # --- canaux --------------------------------------------------------------------------
    def _ntfy(self, a: dict[str, Any], lang: str) -> None:
        title = tr("{0} demande une approbation", a["agent"], lang=lang)
        lines = [f"{a['tool']}.{a['action']}"]
        if args := self._args_text(a):
            lines.append(args)
        lines.append(tr("Expire à {0}. gsn approve {1} / gsn deny {2}", self._expires(a),
                        a["id"], a["id"], lang=lang))  # fmt: skip
        # Publication JSON (accents sans souci d'en-têtes) : POST sur la racine du serveur ntfy.
        base, _, topic = self.ntfy_url.rstrip("/").rpartition("/")
        body: dict[str, Any] = {"topic": topic, "title": title, "message": "\n".join(lines),
                                "tags": ["shield"], "priority": 4}  # fmt: skip
        if link := self.dashboard_link():
            body["click"] = link
            body["actions"] = [{"action": "view", "label": tr("Ouvrir", lang=lang), "url": link}]
        headers = {"Authorization": f"Bearer {self.ntfy_token}"} if self.ntfy_token else None
        code, _ = self.post(base, json_body=body, headers=headers)
        if code >= 300:
            raise RuntimeError(f"ntfy HTTP {code}")

    def _slack(self, a: dict[str, Any], lang: str) -> None:
        lines = [
            tr(
                "*{0}* demande une approbation : `{1}.{2}`",
                a["agent"],
                a["tool"],
                a["action"],
                lang=lang,
            ),  # fmt: skip
        ]
        if args := self._args_text(a):
            lines.append(f"```{args}```")
        lines.append(tr("Expire à {0}. `gsn approve {1}` / `gsn deny {2}`", self._expires(a),
                        a["id"], a["id"], lang=lang))  # fmt: skip
        if link := self.dashboard_link():
            lines.append(f"<{link}|{tr('Ouvrir le tableau de bord', lang=lang)}>")
        code, _ = self.post(self.slack_url, json_body={"text": "\n".join(lines)})
        if code >= 300:
            raise RuntimeError(f"Slack HTTP {code}")

    def _webhook(self, kind: str, a: dict[str, Any]) -> None:
        if not self.with_args:  # le résultat de l'outil reprend souvent les arguments
            a = {k: v for k, v in a.items() if k not in ("arguments", "result")}
        body = {
            "type": kind,
            "approval": a,
            "approve": f"gsn approve {a['id']}",
            "deny": f"gsn deny {a['id']}",
        }
        if link := self.dashboard_link():
            body["dashboard"] = link
        code, _ = self.post(self.webhook_url, json_body=body)
        if code >= 300:
            raise RuntimeError(f"webhook HTTP {code}")

    def _tg(self, method: str, payload: dict[str, Any], timeout: float = 10) -> Any:
        code, body = self.post(
            f"{TELEGRAM_API}/bot{self.tg_token}/{method}", json_body=payload, timeout=timeout
        )
        if code >= 300 or not (body or {}).get("ok"):
            desc = (body or {}).get("description", "")
            raise RuntimeError(f"Telegram {method} HTTP {code} {desc}".strip())
        return body.get("result")

    def _telegram_text(self, a: dict[str, Any], lang: str, status: str | None = None) -> str:
        e = html.escape
        parts = [
            tr("🛡 <b>{0}</b> demande une approbation", e(a["agent"]), lang=lang),
            f"<code>{e(a['tool'])}.{e(a['action'])}</code>  #{a['id']}",
        ]
        if args := self._args_text(a):
            parts.append(f"<pre>{e(args)}</pre>")
        if status:
            parts.append(e(status))
        else:
            parts.append(tr("Expire à {0}.", self._expires(a), lang=lang))
        if link := self.dashboard_link():
            parts.append(f'<a href="{e(link)}">{tr("Tableau de bord", lang=lang)}</a>')
        return "\n".join(parts)

    def _keyboard(self, a: dict[str, Any], lang: str) -> dict[str, Any]:
        return {
            "inline_keyboard": [[
                {"text": tr("✅ Approuver", lang=lang),
                 "callback_data": f"{CALLBACK_PREFIX}:approve:{a['id']}"},
                {"text": tr("⛔ Refuser", lang=lang),
                 "callback_data": f"{CALLBACK_PREFIX}:deny:{a['id']}"},
            ]]
        }  # fmt: skip

    def _telegram_send(self, a: dict[str, Any], lang: str) -> None:
        payload: dict[str, Any] = {
            "chat_id": self.tg_chat,
            "text": self._telegram_text(a, lang),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if self.tg_buttons:
            payload["reply_markup"] = self._keyboard(a, lang)
        msg = self._tg("sendMessage", payload)
        with self._lock:
            self._tg_messages[int(a["id"])] = int(msg["message_id"])

    def _telegram_edit(self, a: dict[str, Any], lang: str) -> None:
        with self._lock:
            mid = self._tg_messages.pop(int(a["id"]), None)
        if mid is None:  # demande antérieure au redémarrage : on ne retrouve pas le message
            return
        self._tg("editMessageText", {
            "chat_id": self.tg_chat, "message_id": mid, "parse_mode": "HTML",
            "text": self._telegram_text(a, lang, self.status_line(a)),
            "disable_web_page_preview": True,
        })  # fmt: skip

    # --- boutons Telegram ----------------------------------------------------------------
    def handle_update(
        self, update: dict[str, Any], decide: Callable[[int, str, str], dict[str, Any]]
    ) -> str | None:
        """Traite un clic sur un bouton ; renvoie le texte affiché à la personne (ou None).

        `decide(id, "approve" | "deny", acteur)` applique la décision et renvoie l'approbation.
        """
        cq = update.get("callback_query")
        if not cq:
            return None
        data = str(cq.get("data") or "")
        chat = str(((cq.get("message") or {}).get("chat") or {}).get("id", ""))
        user = cq.get("from") or {}
        uid = str(user.get("id", ""))
        reply: str
        parts = data.split(":")
        if len(parts) != 3 or parts[0] != CALLBACK_PREFIX or parts[1] not in ("approve", "deny"):
            reply = tr("Bouton inconnu.")
        elif chat != self.tg_chat or (self.tg_users and uid not in self.tg_users):
            log.warning("Telegram decision refused: chat %s, user %s", chat, uid)
            reply = tr("Tu n'es pas autorisé à décider.")
        else:
            actor = f"telegram:{user.get('username') or uid}"
            try:
                a = decide(int(parts[2]), parts[1], actor)
                reply = self.status_line(a)
            except DecisionError as exc:
                reply = str(exc)
        try:
            answer = {"callback_query_id": cq.get("id"), "text": reply[:190]}
            self._tg("answerCallbackQuery", answer)
        except Exception as exc:  # noqa: BLE001
            log.warning("Telegram answerCallbackQuery: %s", exc)
        return reply

    def poll_forever(
        self, decide: Callable[[int, str, str], dict[str, Any]], stop: threading.Event
    ) -> None:
        offset, backoff = None, 5.0
        while not stop.is_set():
            try:
                payload: dict[str, Any] = {"timeout": 25, "allowed_updates": ["callback_query"]}
                if offset is not None:
                    payload["offset"] = offset
                updates = self._tg("getUpdates", payload, timeout=35) or []
                backoff = 5.0
                for u in updates:
                    offset = int(u["update_id"]) + 1
                    self.handle_update(u, decide)
            except Exception as exc:  # noqa: BLE001
                log.warning("Telegram polling: %s (retry in %.0f s)", exc, backoff)
                stop.wait(backoff)
                backoff = min(backoff * 2, 300.0)


class DecisionError(Exception):
    """Décision impossible (demande inconnue, déjà traitée) : message pour la personne."""

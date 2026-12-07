"""Modèle de ressources Garnison : Agent, Tool, Secret, Policy (garnison.dev/v1).

Les noms de champs reprennent exactement ceux des manifestes YAML (camelCase,
sauf `approval.required_for`, conservé tel que dans la spécification produit).
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from . import API_VERSION
from .units import Cpu, Cron, Duration, Memory, MoneyAmount

_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
_LABEL_KEY_RE = re.compile(r"^[A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?$")


def _check_name(value: str) -> str:
    if not _NAME_RE.match(value):
        import unicodedata

        ascii_ = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
        suggestion = re.sub(r"[^a-z0-9-]+", "-", ascii_.lower()).strip("-")[:63]
        hint = "Minuscules, chiffres et tirets, 63 caractères au plus, sans tiret au bord."
        if suggestion and _NAME_RE.match(suggestion):
            hint += f" Par exemple `{suggestion}`."
        raise PydanticCustomError("garnison", f"Nom invalide : `{value}`.", {"hint": hint})
    return value


def _check_labels(value: dict[str, str]) -> dict[str, str]:
    for key in value:
        if not _LABEL_KEY_RE.match(key):
            raise PydanticCustomError(
                "garnison",
                f"Clé de label invalide : `{key}`.",
                {"hint": "Lettres, chiffres, `-`, `_` et `.`, 63 caractères au plus."},
            )
    return value


Name = Annotated[str, AfterValidator(_check_name)]
Labels = Annotated[dict[str, str], AfterValidator(_check_labels)]


class Strict(BaseModel):
    """Base : tout champ inconnu est refusé."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Metadata(Strict):
    name: Name
    labels: Labels = Field(default_factory=dict)
    description: str | None = None


class Limits(Strict):
    maxTokensPerRun: int | None = Field(default=None, gt=0)
    maxCostPerDay: MoneyAmount | None = None
    timeout: Duration | None = None
    maxToolCallsPerRun: int | None = Field(default=None, gt=0)
    maxRepeatedCalls: int | None = Field(default=None, ge=2)


# --- Agent -------------------------------------------------------------------------

Provider = Literal["anthropic", "openai", "ollama", "vllm"]
NetworkMode = Literal["none", "restricted", "open"]


class ModelRef(Strict):
    """Un modèle de secours (ou de remplacement) : même forme que `model`, sans secours."""

    provider: Provider
    name: str = Field(min_length=1)
    secretRef: Name | None = None
    baseUrl: str | None = None


def parse_model_ref(value: Any) -> Any:
    """`ollama/qwen2.5:3b` → {provider, name} ; un objet passe tel quel."""
    if isinstance(value, str):
        provider, sep, name = value.partition("/")
        if not sep or not name:
            raise ValueError(
                f"`{value}` : forme attendue `fournisseur/modèle` (ex. ollama/qwen2.5:3b)"
            )
        return {"provider": provider, "name": name}
    return value


class Model(Strict):
    provider: Provider
    name: str = Field(min_length=1)
    secretRef: Name | None = None
    baseUrl: str | None = None
    # Modèles de secours, essayés dans l'ordre si le principal tombe (erreur, délai dépassé,
    # clé refusée) ou si le budget du jour est atteint (secours gratuit seulement).
    fallback: list[Annotated[ModelRef, BeforeValidator(parse_model_ref)]] = Field(
        default_factory=list
    )
    # Après une bascule, le principal est réessayé passé ce délai (secondes).
    fallbackRetryAfter: int = Field(default=300, ge=10, le=86400)


class Prompt(Strict):
    file: str | None = None
    text: str | None = None


class Runtime(Strict):
    image: str = "garnison/runtime-python:0.7"
    cpu: Cpu = 1.0
    memory: Memory = 512 * 1024**2
    network: NetworkMode = "restricted"


class ToolGrant(Strict):
    ref: Name
    actions: list[str] = Field(min_length=1)


class Trigger(Strict):
    schedule: Cron | None = None
    webhook: bool = False


class Checkpoint(Strict):
    """Sauvegarde de l'état d'un run (conversation, compteurs) pour reprendre après coupure.

    every : tool_call (après chaque appel d'outil), step (après chaque tour modèle + outils),
    manual (aucune sauvegarde automatique : un run interrompu échoue).
    """

    every: Literal["tool_call", "step", "manual"] = "tool_call"
    retain: int = Field(default=10, ge=1, le=1000)
    maxResumes: int = Field(default=3, ge=0, le=20)


class Approval(Strict):
    required_for: list[str] = Field(default_factory=list)
    timeout: Duration | None = None


class PublicStatus(Strict):
    """Page de statut publique : désactivée par défaut. Seuls le nom public, la description,
    l'état et la disponibilité y paraissent (ni nom interne, ni outils, ni coûts, ni logs)."""

    enabled: bool = False
    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _named(self) -> PublicStatus:
        if self.enabled and not (self.name or "").strip():
            raise PydanticCustomError(
                "garnison",
                "Page de statut : un nom public est obligatoire.",
                {
                    "hint": "Ajoute `publicStatus.name` (le nom interne de l'agent n'est jamais affiché)."
                },
            )
        return self


class AgentSpec(Strict):
    model: Model
    prompt: Prompt
    runtime: Runtime = Field(default_factory=Runtime)
    tools: list[ToolGrant] = Field(default_factory=list)
    limits: Limits = Field(default_factory=Limits)
    trigger: Trigger = Field(default_factory=Trigger)
    checkpoint: Checkpoint = Field(default_factory=Checkpoint)
    approval: Approval = Field(default_factory=Approval)
    publicStatus: PublicStatus = Field(default_factory=PublicStatus)


# --- Tool --------------------------------------------------------------------------


class AllowedAgents(Strict):
    selector: Labels = Field(default_factory=dict)


class Mount(Strict):
    """Dossier de l'hôte monté dans le conteneur de l'outil, toujours en lecture seule."""

    hostPath: str = Field(min_length=1)
    path: str = Field(min_length=1)


class ToolSpec(Strict):
    type: Literal["mcp"]
    transport: Literal["http", "stdio"]
    # http externe : `url`. http géré par Garnison : `image` (+ `port`, `path`, `command`).
    # stdio : `command`, exécutée par le pont garnison/mcp-bridge dans un conteneur dédié.
    url: str | None = None
    image: str | None = None
    port: int = Field(default=8000, ge=1, le=65535)
    path: str = "/mcp"
    command: list[str] | None = None
    env: dict[str, str] = Field(default_factory=dict)
    mounts: list[Mount] = Field(default_factory=list)
    # Secret présenté au serveur MCP par la passerelle, en `Authorization: Bearer`.
    secretRef: Name | None = None
    allowedAgents: AllowedAgents = Field(default_factory=AllowedAgents)

    @property
    def managed(self) -> bool:
        """Vrai si Garnison fait tourner le serveur MCP lui-même."""
        return self.transport == "stdio" or self.image is not None


# --- Secret ------------------------------------------------------------------------


class SecretSource(Strict):
    # store : valeur chiffrée dans Garnison (`gsn secret create`) ; env : variable de
    # secrets.env lue par les passerelles (ancienne méthode) ; file : non utilisé pour l'instant.
    store: bool = False
    env: str | None = None
    file: str | None = None
    value: Any = None  # interdit : détecté par la validation sémantique pour un message clair


class SecretSpec(Strict):
    source: SecretSource


# --- Policy ------------------------------------------------------------------------


class ModelRules(Strict):
    allow: list[str] = Field(min_length=1)


class ToolDeny(Strict):
    ref: Name
    actions: list[str] = Field(min_length=1)


class ToolRules(Strict):
    deny: list[ToolDeny] = Field(default_factory=list)


class PolicySpec(Strict):
    selector: Labels = Field(default_factory=dict)
    models: ModelRules | None = None
    tools: ToolRules | None = None
    limits: Limits | None = None
    network: list[NetworkMode] | None = Field(default=None, min_length=1)


# --- Enveloppes --------------------------------------------------------------------


class _Resource(Strict):
    apiVersion: Literal["garnison.dev/v1"] = API_VERSION
    metadata: Metadata


class Agent(_Resource):
    kind: Literal["Agent"] = "Agent"
    spec: AgentSpec


class Tool(_Resource):
    kind: Literal["Tool"] = "Tool"
    spec: ToolSpec


class Secret(_Resource):
    kind: Literal["Secret"] = "Secret"
    spec: SecretSpec


class Policy(_Resource):
    kind: Literal["Policy"] = "Policy"
    spec: PolicySpec


Resource = Agent | Tool | Secret | Policy
KINDS: dict[str, type[_Resource]] = {
    "Agent": Agent,
    "Tool": Tool,
    "Secret": Secret,
    "Policy": Policy,
}

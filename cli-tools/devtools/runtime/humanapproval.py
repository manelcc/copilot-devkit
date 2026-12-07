from __future__ import annotations

from datetime import datetime
from typing import Any

from .errors import ValidationError


def decision_actor(approval: dict[str, Any]) -> str:
    decision = approval.get("decided_by")
    if not isinstance(decision, dict) or not approval.get("decided_at"):
        raise ValidationError(["falta la decision humana y su fecha"])
    if decision.get("interactive") is True and decision.get("channel", "terminal") == "terminal":
        actor = decision.get("user")
        if isinstance(actor, str) and actor.strip():
            return actor
    if (decision.get("channel") == "chat" and decision.get("interactive") is False
            and isinstance(decision.get("quote"), str) and len(decision["quote"].strip()) >= 2):
        return "chat"
    raise ValidationError(["la aprobacion no contiene una confirmacion humana valida por terminal o chat"])


def require_approval(state: Any, approval_id: str, action: str, params_hash: str,
                     now: datetime, allow_consumed: bool = False) -> dict[str, Any]:
    approval = next((item for item in state.approvals if item.get("id") == approval_id), None)
    statuses = ("granted", "consumed") if allow_consumed else ("granted",)
    if (not approval or approval.get("status") not in statuses or approval.get("action") != action
            or approval.get("state") != state.current_state or approval.get("params_hash") != params_hash):
        raise ValidationError(["la aprobacion no esta vigente o no corresponde al run, estado, accion y parametros"])
    decision_actor(approval)
    try:
        decided = datetime.fromisoformat(approval["decided_at"])
        requested = datetime.fromisoformat(approval["requested_at"])
        expires = datetime.fromisoformat(approval["expires_at"])
        if (decided.tzinfo is None or requested.tzinfo is None or expires.tzinfo is None
            or not requested <= decided <= now < expires):
            raise ValueError("fecha de decision fuera de intervalo")
    except (ValueError, TypeError, KeyError) as exc:
        raise ValidationError(["fecha de decision humana invalida"]) from exc
    return approval
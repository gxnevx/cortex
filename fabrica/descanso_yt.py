"""Descanso do YouTube: quando ele pede "confirme que voce nao e um robo", o CORTEX para de pedir coisas a ele.

O bloqueio e por excesso de pedidos deste PC (baixar videos, legendas, chat, buscas). Tentar video atras de video
mantem o bloqueio: de 18 a 21/12 foram mais de 200 bloqueios por dia e a producao caiu de 10-18 para 0-6 cortes.
No primeiro bloqueio o CORTEX descansa do YouTube por 6 h (nao baixa, nao busca, nao le views por la) e corta de
Twitch e Kick enquanto isso. Bloqueou de novo em ate 24 h depois de voltar: dobra (12 h, depois 24 h, no maximo).
Postar continua normal: o envio e pelo navegador logado, outro caminho.
"""
from __future__ import annotations

import time
from datetime import datetime

from . import andamento, log, paths

_log = log.get("descanso_yt")
STATE = paths.STATE / "youtube_descanso.json"
BASE_H = 6.0
MAX_H = 24.0
JANELA_H = 24.0       # bloqueio de novo ate 24 h depois de voltar: o descanso seguinte dobra


def _st() -> dict:
    try:
        return andamento.read_json(STATE) or {}
    except Exception:  # noqa: BLE001
        return {}


def ate() -> float:
    """Ate quando o YouTube esta em descanso (0 = nao esta)."""
    v = float(_st().get("ate") or 0)
    return v if v > time.time() else 0.0


def ativo() -> bool:
    return ate() > 0


def marcar(motivo: str = "") -> float:
    """Registra um bloqueio do YouTube. Ja em descanso: nao mexe (sao os pedidos que ja estavam no ar)."""
    agora = time.time()
    st = _st()
    if float(st.get("ate") or 0) > agora:
        return float(st["ate"])
    n = int(st.get("n") or 0) + 1 if agora - float(st.get("ate") or 0) < JANELA_H * 3600 else 1
    horas = min(MAX_H, BASE_H * 2 ** (n - 1))
    st.update(ate=agora + horas * 3600, n=n, desde=agora, motivo=str(motivo)[:200])
    st.setdefault("historico", []).append({"ts": round(agora), "horas": horas})
    st["historico"] = st["historico"][-30:]
    try:
        andamento.write_json(STATE, st)
    except Exception as e:  # noqa: BLE001
        _log.warning("descanso do YouTube: nao gravei o estado: %s", e)
    _log.warning("YouTube pediu confirmacao de robo: descanso de %.0f h (ate %s); cortando de Twitch e Kick",
                 horas, datetime.fromtimestamp(agora + horas * 3600).strftime("%d/%m %H:%M"))
    return agora + horas * 3600


def texto() -> str:
    a = ate()
    return f"em descanso até {datetime.fromtimestamp(a):%d/%m %H:%M} (pediu confirmação de robô); cortando de Twitch e Kick" if a else ""

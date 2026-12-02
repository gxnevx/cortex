"""Campanha do dono: por alguns dias, os cortes de um canal indicado saem em mais quantidade.

busca:
  indicados:
    - {canal: "@Canal", nome: "NOME", prioridade: true, so_com: [palavra], ate: "AAAA-MM-DD", gosto: "...",
       volume: {youtube: 5, tiktok: 6, instagram: 3}, intervalo_min: {youtube: 90, tiktok: 60, instagram: 150}}

Enquanto tem corte da campanha esperando uma rede, o limite do dia nessa rede sobe para `volume` (passa do teto e da
atencao, que corta o volume pela metade) e o intervalo minimo cai para `intervalo_min`. Os posts a mais do dia so
podem ser da campanha, e ela sai na frente da fila. A pausa de saude continua valendo.

Corte da campanha = veio do canal dela e o titulo do corte tem uma palavra de so_com.
Do canal pedido com so_com, corte sem nenhuma das palavras no titulo fica fora da fila (fora do pedido), mesmo
depois do prazo: o video pode ter o Neymar no titulo e a IA cortar so o Neto falando de outro assunto.
Acaba sozinha: depois do dia `ate`, ou no primeiro corte daquele canal removido ou bloqueado por direitos autorais em
qualquer rede. Ai os cortes dela saem da fila e o canal sai da busca.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from . import db, indicados

PROBLEMAS = ("removido", "direitos", "violacao")
MAX_FALHAS = 3
_CACHE: dict = {}
_DENTRO: set = set()


def limpar() -> None:
    _CACHE.clear()


def _problemas() -> list:
    """Videos-fonte de cortes que foram removidos ou bloqueados por direitos (60 s de cache)."""
    agora = time.time()
    if _CACHE.get("prob_ts", 0.0) > agora - 60:
        return _CACHE["prob"]
    marcas = ",".join("?" * len(PROBLEMAS))
    rs = db.conn().execute(
        f"SELECT DISTINCT v.channel, v.data, v.title FROM post_metrics m JOIN clips c ON c.id = m.clip_id "
        f"JOIN videos v ON v.id = c.video_id WHERE m.status IN ({marcas})", PROBLEMAS).fetchall()
    out = []
    for r in rs:
        try:
            url = (json.loads(r["data"] or "{}") or {}).get("channel_url")
        except ValueError:
            url = None
        out.append(SimpleNamespace(channel=r["channel"], channel_url=url, title=r["title"]))
    _CACHE.update(prob_ts=agora, prob=out)
    return out


def parada(x: dict) -> bool:
    """Campanha que teve corte do canal dela removido ou bloqueado por direitos: acabou."""
    if not x.get("volume"):
        return False
    try:
        return any(indicados.casa(x, v, titulo=False) for v in _problemas())
    except Exception:  # noqa: BLE001
        return False


def ativas(cfg: Any) -> list[dict]:
    return [x for x in indicados.lista(cfg) if x.get("volume")]


def do_clip(clip: Any, cfg: Any) -> dict | None:
    """A campanha deste corte, ou None."""
    if cfg is None or not ativas(cfg):
        return None
    x = indicados.do_clip(clip, cfg)
    if not x or not x.get("volume"):
        return None
    return x if indicados.tem_palavras(clip.plan.title, x) else None


def _com_palavras(cfg: Any) -> list[dict]:
    """Indicacoes com so_com, no prazo ou nao (o pedido do dono continua valendo para o que sobrou na fila)."""
    v = cfg.get("busca.indicados", []) if cfg is not None else []
    return [x for x in v or [] if isinstance(x, dict) and indicados._palavras(x)]


def bloqueado(clip: Any, cfg: Any) -> bool:
    """Sai da fila: corte de campanha que parou por direitos autorais, ou corte de canal pedido so com certas
    palavras (so_com) que nao tem nenhuma delas no titulo (fora do pedido)."""
    paradas = [x for x in indicados.bruta(cfg) if x.get("volume") and parada(x)]
    pedidas = _com_palavras(cfg)
    if not paradas and not pedidas:
        return False
    v = indicados.video_do_clip(clip)
    if v is None:
        return False
    if any(indicados.casa(x, v, titulo=False) for x in paradas):
        return True
    return any(indicados.casa(x, v, titulo=False) and not indicados.tem_palavras(clip.plan.title, x) for x in pedidas)


def _vol(x: dict, platform: str, campo: str = "volume") -> float:
    try:
        return float((x.get(campo) or {}).get(platform) or 0)
    except (TypeError, ValueError, AttributeError):
        return 0.0


def esperando(platform: str, cfg: Any) -> dict | None:
    """Campanha com corte pronto esperando esta rede (30 s de cache)."""
    if platform in _DENTRO or not any(_vol(x, platform) > 0 for x in ativas(cfg)):
        return None
    chave = "esp:" + platform
    agora = time.time()
    if _CACHE.get(chave + ":ts", 0.0) > agora - 30:
        return _CACHE[chave]
    _DENTRO.add(platform)
    achou = None
    try:
        from . import exclusivas

        if platform in exclusivas.redes(cfg):     # rede exclusiva: o que ela pegaria agora (repetidos inclusive)
            from .autopilot import queue

            cands = exclusivas.candidatos(platform, cfg, queue(cfg))
        else:
            cands = [c for c in db.clips_by_status("aprovado") if Path(c.path).exists()
                     and not db.already_posted(c.plan.id, platform) and db.failed_attempts(c.plan.id, platform) < MAX_FALHAS]
        for c in cands:
            x = do_clip(c, cfg)
            if x and _vol(x, platform) > 0:
                achou = x
                break
    except Exception:  # noqa: BLE001
        achou = None
    finally:
        _DENTRO.discard(platform)
    _CACHE[chave], _CACHE[chave + ":ts"] = achou, agora
    return achou


def limite(platform: str, cfg: Any) -> int:
    """Posts por dia nesta rede pela campanha (0 = sem campanha esperando aqui)."""
    x = esperando(platform, cfg)
    return int(_vol(x, platform)) if x else 0


def intervalo_min(platform: str, cfg: Any) -> float | None:
    """Intervalo minimo da campanha nesta rede, em minutos (None = o normal)."""
    x = esperando(platform, cfg)
    v = _vol(x, platform, "intervalo_min") if x else 0.0
    return v or None


ESPERA_RODADA_H = 2.0     # no maximo 1 rodada da campanha a cada 2 h
MIN_NA_FILA = 3           # com menos cortes dela que isso esperando, faz outra rodada


def precisa_rodar(cfg: Any, ultima: float) -> dict | None:
    """Campanha com poucos cortes dela na fila e sem rodada dela nas ultimas horas (ignora a fila cheia de outros)."""
    if time.time() - float(ultima or 0) < ESPERA_RODADA_H * 3600:
        return None
    clips = db.clips_by_status("aprovado", "planejado")
    for x in ativas(cfg):
        if sum(1 for c in clips if do_clip(c, cfg) == x) < MIN_NA_FILA:
            return x
    return None


def links(cfg: Any, x: dict, n: int = 2) -> list[str]:
    """Videos recentes do canal da campanha com as palavras no titulo e ainda nao cortados, os mais vistos primeiro."""
    canal = str(x.get("canal") or "").strip()
    if not canal.startswith("@"):
        return []
    import yt_dlp

    vistos = {r[0] for r in db.conn().execute("SELECT id FROM videos WHERE status IN ('processado', 'falhou', 'ignorado')")}
    achou: dict[str, int] = {}
    opts = {"extract_flat": True, "quiet": True, "no_warnings": True, "playlistend": 25, "skip_download": True}
    for aba in ("videos", "streams"):
        try:
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(f"https://www.youtube.com/{canal}/{aba}", download=False) or {}
        except Exception:  # noqa: BLE001
            continue
        for e in info.get("entries") or []:
            vid = (e or {}).get("id")
            if (not vid or f"youtube:{vid}" in vistos or e.get("live_status") in ("is_live", "is_upcoming")
                    or not indicados.tem_palavras(e.get("title"), x)):
                continue
            achou[vid] = int(e.get("view_count") or 0)
    return [f"https://www.youtube.com/watch?v={v}" for v in sorted(achou, key=lambda v: achou[v], reverse=True)[:n]]

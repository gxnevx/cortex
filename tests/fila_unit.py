"""Testes offline da fila do produtor (autopilot.pendentes). Banco TEMPORARIO, sem rede.

Caso real de 03/12: 13 cortes ja postados no YouTube esperando o TikTok em pausa contavam como fila cheia, o produtor
parou e o YouTube ficou sem nada para postar.

Rode: .venv\\Scripts\\python.exe tests\\fila_unit.py
"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fabrica import paths  # noqa: E402

REAL_DB = paths.DB_PATH
TMP = Path(tempfile.mkdtemp(prefix="cortex_fila_"))
paths.DATA = TMP
paths.DB_PATH = TMP / "fabrica_teste.db"
paths.STATE = TMP / "estado"
assert paths.DB_PATH != REAL_DB

from fabrica import autopilot, db, metrics  # noqa: E402
from fabrica.config import Config  # noqa: E402
from fabrica.models import Candidate, ClipPlan, PostResult, RenderedClip  # noqa: E402

FALHAS = []


def check(nome, ok):
    print(("ok  " if ok else "FALHOU ") + nome)
    if not ok:
        FALHAS.append(nome)


C = Config({"busca": {"indicados": []},
            "publicacao": {"plataformas": ["youtube", "tiktok", "instagram"], "redes_exclusivas": ["instagram"],
                           "max_posts_por_dia": {"youtube": 3, "tiktok": 4, "instagram": 2},
                           "aquecimento": {"ativo": False}},
            "estrategia": {"decide_quantidade": False}, "metricas": {"perfis": {}}})


def add(cid, redes=()):
    arq = TMP / f"{cid}.mp4"
    arq.write_bytes(b"x")
    plan = ClipPlan(id=cid, source_id=f"youtube:{cid}", start=0.0, end=40.0, title=f"corte {cid}", category="humor",
                    layout="full", hashtags=["#teste"], score=70)
    db.save_plan(plan, "run_teste")
    db.save_rendered(RenderedClip(plan=plan, path=str(arq), duration=40.0, layout="full"))
    db.set_clip_status(cid, "aprovado")
    db.upsert_video(Candidate(id=f"youtube:{cid}", platform="youtube", url=f"https://youtu.be/{cid}", title="video",
                              channel="Canal", channel_url="https://www.youtube.com/@canal"), status="processado")
    for p in redes:
        db.save_post(PostResult(clip_id=cid, platform=p, ok=True, url=f"https://x/{cid}/{p}", ts=time.time()))


add("novo")                                   # nao saiu em lugar nenhum
add("so_yt", ["youtube"])                     # falta o TikTok
add("yt_tt", ["youtube", "tiktok"])           # so a exclusiva (que repete) poderia pegar
add("so_ig", ["instagram"])                   # saiu so na exclusiva: o conjunto pula
for i in range(12):
    add(f"velho{i}", ["youtube"])             # o caso de 03/12: muitos esperando o TikTok

ids = lambda cs: {c.plan.id for c in cs}  # noqa: E731
orig = metrics.volume_factor

metrics.volume_factor = lambda p, c: 1.0
pend = ids(autopilot.pendentes(C))
check("TikTok liberado mas lento: vale a rede com menos corte esperando (o YouTube)", pend == {"novo"})
check("o que so a exclusiva pegaria nao conta", "yt_tt" not in pend and "so_ig" not in pend)

metrics.volume_factor = lambda p, c: 0.0 if p == "youtube" else 1.0
pend = ids(autopilot.pendentes(C))
check("so o TikTok liberado: conta o que falta nele", "novo" in pend and "so_yt" in pend and "velho0" in pend and len(pend) == 14)

metrics.volume_factor = lambda p, c: 0.0 if p == "tiktok" else 1.0
pend = ids(autopilot.pendentes(C))
check("TikTok em pausa: so o novo segura a producao", pend == {"novo"})
check("e a fila do produtor fica abaixo do alvo", len(pend) < autopilot.target_queue(C))
check("os cortes continuam na fila para quando o TikTok voltar", len(autopilot.queue(C)) == 16)

metrics.volume_factor = lambda p, c: 0.0
check("tudo em pausa: so o que nao saiu em lugar nenhum", ids(autopilot.pendentes(C)) == {"novo"})
metrics.volume_factor = orig

print("TUDO OK" if not FALHAS else f"FALHAS: {FALHAS}")
sys.exit(1 if FALHAS else 0)

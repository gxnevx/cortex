"""Testes offline da campanha do dono (fabrica.campanha + indicados com so_com/ate/volume). Banco TEMPORARIO, sem rede.

Rode: .venv\\Scripts\\python.exe tests\\campanha_unit.py
"""
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fabrica import paths  # noqa: E402

REAL_DB = paths.DB_PATH
TMP = Path(tempfile.mkdtemp(prefix="cortex_camp_"))
paths.DATA = TMP
paths.DB_PATH = TMP / "fabrica_teste.db"
paths.STATE = TMP / "estado"
assert paths.DB_PATH != REAL_DB

from fabrica import campanha, db, indicados, metrics, policy  # noqa: E402
from fabrica.config import Config  # noqa: E402
from fabrica.models import Candidate, ClipPlan, PostResult, RenderedClip  # noqa: E402
from fabrica.pipeline import publish_order  # noqa: E402

URL = "https://www.youtube.com/@OsDonosDaBola"
AMANHA = (date.today() + timedelta(days=1)).isoformat()
ONTEM = (date.today() - timedelta(days=1)).isoformat()
FALHAS = []


def check(nome, ok):
    print(("ok  " if ok else "FALHOU ") + nome)
    if not ok:
        FALHAS.append(nome)


def entrada(ate=AMANHA):
    return {"canal": "@OsDonosDaBola", "nome": "Os Donos da Bola", "prioridade": True, "so_com": ["neymar"], "ate": ate,
            "volume": {"youtube": 5, "tiktok": 6}, "intervalo_min": {"youtube": 90, "tiktok": 60}, "gosto": "o Neymar"}


def cfg(ate=AMANHA, extra=None):
    ind = [{"canal": "@RodrigoF", "nome": "EL GATO", "prioridade": False, "gosto": "jogo"}, entrada(ate)]
    return Config({"busca": {"indicados": ind + (extra or [])},
                   "publicacao": {"plataformas": ["youtube", "tiktok"], "max_posts_por_dia": {"youtube": 3, "tiktok": 4},
                                  "intervalo_minimo_min": {"youtube": 150, "tiktok": 90}, "aquecimento": {"ativo": False}},
                   "estrategia": {"decide_quantidade": False}, "metricas": {"perfis": {}}})


def add(cid, titulo, video, canal="Os Donos da Bola", url=URL, video_titulo="OS DONOS DA BOLA COM NEYMAR - 01/12/2026"):
    arq = TMP / f"{cid}.mp4"
    arq.write_bytes(b"x")
    plan = ClipPlan(id=cid, source_id=f"youtube:{video}", start=0.0, end=40.0, title=titulo, category="esporte",
                    layout="full", hashtags=["#teste"], score=70)
    db.save_plan(plan, "run_teste")
    db.save_rendered(RenderedClip(plan=plan, path=str(arq), duration=40.0, layout="full"))
    db.set_clip_status(cid, "aprovado")
    db.upsert_video(Candidate(id=f"youtube:{video}", platform="youtube", url=f"https://youtu.be/{video}",
                              title=video_titulo, channel=canal, channel_url=url), status="processado")
    return next(c for c in db.clips_by_status("aprovado") if c.plan.id == cid)


C = cfg()
# ---------------------------------------------------------------- indicacao com so_com e prazo
vid = SimpleNamespace(channel="Os Donos da Bola", channel_url=URL, title="NEYMAR SE DESPEDE DO CRAQUE NETO")
sem = SimpleNamespace(channel="Os Donos da Bola", channel_url=URL, title="NETO DETONA O CORINTHIANS")
outro = SimpleNamespace(channel="Outro Canal", channel_url="https://www.youtube.com/@outro", title="Neymar faz gol")
check("video do canal com Neymar no titulo e da campanha", (indicados.do_video(vid, C) or {}).get("nome") == "Os Donos da Bola")
check("video do canal sem Neymar nao e indicado", indicados.do_video(sem, C) is None)
check("e fica fora da busca", bool(indicados.fora_do_pedido(sem, C)) and indicados.fora_do_pedido(vid, C) is None)
check("Neymar em outro canal nao entra na campanha", indicados.do_video(outro, C) is None and indicados.fora_do_pedido(outro, C) is None)
check("palavra inteira: 'neymarzinho' nao conta", not indicados.tem_palavras("o neymarzinho", entrada()))
check("canal entra na busca enquanto vale", "@OsDonosDaBola" in indicados.canais(C))
check("depois do prazo sai da busca", "@OsDonosDaBola" not in indicados.canais(cfg(ONTEM)) and indicados.do_video(vid, cfg(ONTEM)) is None)
check("o ultimo dia ainda vale", indicados.do_video(vid, cfg(date.today().isoformat())) is not None)

# ---------------------------------------------------------------- cortes da campanha, limite e intervalo
c1 = add("ney1", "Neymar provoca Velloso ao vivo", "v1")
c2 = add("velloso", "Velloso fala do Corinthians", "v1")
c3 = add("gato", "El Gato hypa o jogo", "v2", canal="Rodrigo", url="https://www.youtube.com/@RodrigoF", video_titulo="live")
check("corte com Neymar e da campanha", campanha.do_clip(c1, C) is not None)
check("corte do mesmo video sem Neymar no titulo nao e", campanha.do_clip(c2, C) is None and campanha.do_clip(c3, C) is None)
check("campanha na frente da fila", [c.plan.id for c in publish_order([c3, c2, c1], C)][0] == "ney1")
campanha.limpar()
check("limite normal continua 3 no YouTube", policy.normal_limit("youtube", C) == 3)
check("com corte da campanha esperando: 5 no YouTube e 6 no TikTok",
      policy.effective_limit("youtube", C) == 5 and policy.effective_limit("tiktok", C) == 6)
check("intervalo cai para 90 min no YouTube", policy.min_interval_s("youtube", C) == 90 * 60)
db.save_post(PostResult(clip_id="ney1", platform="youtube", ok=True, url="https://youtube.com/shorts/x", ts=time.time()))
campanha.limpar()
check("ja postado no YouTube: YouTube volta ao normal, TikTok segue na campanha",
      policy.effective_limit("youtube", C) == 3 and policy.min_interval_s("youtube", C) == 150 * 60
      and policy.effective_limit("tiktok", C) == 6)
campanha.limpar()
check("depois do prazo: tudo normal", policy.effective_limit("tiktok", cfg(ONTEM)) == 4 and campanha.do_clip(c1, cfg(ONTEM)) is None)

# corte do canal sem a palavra no titulo (o Neto falando do Memphis num video do Neymar): fora do pedido
check("corte do canal sem Neymar no titulo sai da fila", campanha.bloqueado(c2, C) and not campanha.bloqueado(c1, C)
      and not campanha.bloqueado(c3, C))
from fabrica import autopilot  # noqa: E402

check("e nao entra no automatico", "velloso" not in [c.plan.id for c in autopilot.queue(C)])
check("continua fora depois do prazo", campanha.bloqueado(c2, cfg(ONTEM)) and not campanha.bloqueado(c1, cfg(ONTEM)))
sem_pal = Config({"busca": {"indicados": [{"canal": "@OsDonosDaBola", "nome": "Os Donos da Bola", "gosto": "tudo"}]}})
check("canal indicado sem so_com: tudo dele vale", not campanha.bloqueado(c2, sem_pal))

# saude: a atencao (metade) nao segura a campanha; a pausa segura
orig = metrics.volume_factor
metrics.volume_factor = lambda p, c: 0.5
campanha.limpar()
check("conta em atencao: a campanha passa por cima", policy.normal_limit("tiktok", C) == 2 and policy.effective_limit("tiktok", C) == 6)
metrics.volume_factor = lambda p, c: 0.0
check("conta em pausa: nem a campanha posta", policy.effective_limit("tiktok", C) == 0)
metrics.volume_factor = orig

# ---------------------------------------------------------------- rodada propria
campanha.limpar()
check("poucos cortes dela na fila: pede rodada", (campanha.precisa_rodar(C, 0.0) or {}).get("nome") == "Os Donos da Bola")
check("rodou ha pouco: espera", campanha.precisa_rodar(C, time.time() - 600) is None)
check("fora do prazo: nao pede", campanha.precisa_rodar(cfg(ONTEM), 0.0) is None)


class FakeYDL:
    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        if url.endswith("/videos"):
            return {"entries": [{"id": "a", "title": "NEYMAR CHEGA NO ESTUDIO", "view_count": 10},
                                {"id": "b", "title": "NETO DETONA", "view_count": 999},
                                {"id": "v1", "title": "OS DONOS DA BOLA COM NEYMAR", "view_count": 5000},
                                {"id": "c", "title": "Neymar e Neto", "view_count": 50}]}
        return {"entries": [{"id": "d", "title": "AO VIVO COM NEYMAR", "view_count": 9, "live_status": "is_live"}]}


import yt_dlp  # noqa: E402

orig_ydl, yt_dlp.YoutubeDL = yt_dlp.YoutubeDL, FakeYDL
links = campanha.links(C, entrada())
yt_dlp.YoutubeDL = orig_ydl
check("links: so com Neymar, nao cortados, sem live rolando, mais vistos primeiro",
      links == ["https://www.youtube.com/watch?v=c", "https://www.youtube.com/watch?v=a"])

# ---------------------------------------------------------------- aviso de direitos: acaba a campanha
pid = int(db.conn().execute("SELECT MAX(id) FROM posts").fetchone()[0])
metrics.record_reading(pid, views=0, status="direitos")
campanha.limpar()
check("aviso de direitos num corte do canal: campanha parada", campanha.parada(entrada()))
check("o canal sai da busca e da prioridade", "@OsDonosDaBola" not in indicados.canais(C) and campanha.do_clip(c1, C) is None)
check("os cortes do canal saem da fila", campanha.bloqueado(c1, C) and campanha.bloqueado(c2, C) and not campanha.bloqueado(c3, C))

check("fila do automatico sem eles", [c.plan.id for c in autopilot.queue(C)] == ["gato"])
check("limite volta ao normal", policy.effective_limit("tiktok", C) == 4)
check("El Gato continua indicado", (indicados.do_clip(c3, C) or {}).get("nome") == "EL GATO")

print("TUDO OK" if not FALHAS else f"FALHAS: {FALHAS}")
sys.exit(1 if FALHAS else 0)

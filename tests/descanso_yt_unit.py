"""Testes offline do descanso do YouTube (fabrica.descanso_yt). Estado TEMPORARIO, sem rede.

Caso real de 18 a 21/12: o YouTube pediu "confirme que voce nao e um robo" e o CORTEX seguiu tentando video atras de
video (200+ bloqueios por dia), sem cortar quase nada.

Rode: .venv\\Scripts\\python.exe tests\\descanso_yt_unit.py
"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fabrica import paths  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="cortex_ytdesc_"))
paths.DATA = TMP
paths.DB_PATH = TMP / "fabrica_teste.db"
paths.STATE = TMP / "estado"
paths.STATE.mkdir(parents=True, exist_ok=True)

from fabrica import andamento, descanso_yt, download, watcher  # noqa: E402
from fabrica.discovery import saturacao  # noqa: E402
from fabrica.models import NeedsUserAction  # noqa: E402

assert descanso_yt.STATE.parent == paths.STATE
FALHAS = []


def check(nome, ok):
    print(("ok  " if ok else "FALHOU ") + nome)
    if not ok:
        FALHAS.append(nome)


def horas():
    return round((descanso_yt.ate() - time.time()) / 3600, 1)


def voltou_ha(h):
    """Simula: o ultimo descanso acabou ha h horas."""
    st = andamento.read_json(descanso_yt.STATE) or {}
    st["ate"] = time.time() - h * 3600
    andamento.write_json(descanso_yt.STATE, st)


check("sem bloqueio: YouTube liberado", not descanso_yt.ativo() and descanso_yt.texto() == "")

try:
    download._raise_friendly(Exception("ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies"))
    check("bloqueio vira BotCheckError", False)
except download.BotCheckError as e:
    check("bloqueio vira BotCheckError", True)
    check("e nao pede nada ao dono", not isinstance(e, NeedsUserAction) and "cortex login" not in str(e))
check("primeiro bloqueio: 6 h de descanso", descanso_yt.ativo() and horas() == 6.0)

descanso_yt.marcar("de novo, pedido que ja estava no ar")
check("bloqueio durante o descanso nao aumenta", horas() == 6.0)

voltou_ha(2)
descanso_yt.marcar("bloqueou logo depois de voltar")
check("bloqueou de novo em ate 24 h: 12 h", horas() == 12.0)
voltou_ha(1)
descanso_yt.marcar("de novo")
check("e depois 24 h", horas() == 24.0)
voltou_ha(1)
descanso_yt.marcar("de novo")
check("nunca passa de 24 h", horas() == 24.0)

check("durante o descanso o vigia nao le o YouTube", watcher._youtube([("@canal", False, None)], {}, None, time.time() + 5, time.time()) == [])
check("nem a busca de saturacao", saturacao.check(type("C", (), {"title": "assunto bem quente hoje", "channel": "x",
                                                                  "id": "youtube:x"})(), None) is None)
check("o painel avisa", "descanso" in descanso_yt.texto())

voltou_ha(30)
check("passou o descanso: liberado", not descanso_yt.ativo())
descanso_yt.marcar("muito tempo depois")
check("bloqueio muito depois: volta a 6 h", horas() == 6.0)

print("TUDO OK" if not FALHAS else f"FALHAS: {FALHAS}")
sys.exit(1 if FALHAS else 0)

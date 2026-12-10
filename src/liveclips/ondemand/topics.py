"""A IA lê a transcrição em volta de cada pico e decide onde começa e termina o assunto."""
from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from ..ai.taste import taste_block
from ..ai.text import ask_json
from .snap import MIN_POST_ROLL, MIN_PRE_ROLL, sentences

WINDOW_BEFORE = 90
WINDOW_AFTER = 45

TOPICS_PROMPT = """Você é editor de cortes de um perfil brasileiro de clipes (Reels, TikTok, Shorts).
Abaixo estão trechos da transcrição de um vídeo, um por PICO de interesse (risada, chat
explodindo, parte mais repetida pelo público). Cada linha começa com o tempo [m:ss].

Para CADA pico, decida se ali tem um corte que prende quem rola o feed:
- manter=true só se houver um momento claro: o streamer se dando mal (é alvo do chat, de uma
  doação, da IA ou de outro streamer e reage), treta, reação forte a algo inesperado, frase
  marcante ou uma história engraçada. Piada interna da comunidade vale se o setup aparece no trecho;
- inicio e fim em SEGUNDOS desde o começo do vídeo: o corte MAIS CURTO que ainda conta a história
  inteira. O pico (chat/risada) quase sempre vem DEPOIS do gatilho: volte no texto até achar o que
  provocou a reação (a fala de outra pessoa, da IA, do chat ou da doação, a pergunta, o erro) e
  COMECE nela, mesmo que a parte mais engraçada venha depois. Nunca corte o gatilho; corte só o
  tempo morto antes dele. Termine logo depois da reação final e do último comentário que fecha a
  piada, sem deixar o momento "respirar". O que dá para tirar sem perder o entendimento, fica de
  fora. A maioria dos cortes fica entre 20 e 45 s; o máximo é 60 s;
- historia=true apenas quando é uma narrativa contada em etapas (vários acontecimentos em
  sequência, com virada no fim), nunca para um momento que se arrasta; aí a janela pode chegar a
  ~2 min. Na dúvida, historia=false;
- motivo: 1 frase.
Responda só o JSON pedido, com um item por pico (campo "pico" = número do pico).

Vídeo: {title}
Instrução do admin: {instructions}"""


class TopicCut(BaseModel):
    pico: int
    manter: bool
    inicio: float
    fim: float
    motivo: str
    historia: bool = False


class TopicsAnswer(BaseModel):
    cortes: list[TopicCut]


@dataclass
class Topic:
    peak: float
    start: float
    end: float
    why: str
    story: bool = False


def fmt_time(t: float) -> str:
    m, s = divmod(int(t), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def build_topics_prompt(title: str, words: list[dict], peaks: list[int],
                        instructions: str, taste: str = "", context: str = "") -> str:
    sents = sentences(words)
    blocks = []
    for k, p in enumerate(peaks):
        lo, hi = p - WINDOW_BEFORE, p + WINDOW_AFTER
        lines = [f"[{fmt_time(a)}] {txt}" for a, b, txt in sents if b >= lo and a <= hi]
        blocks.append(f"### Pico {k} (em {fmt_time(p)})\n" + ("\n".join(lines) or "(sem fala)"))
    head = TOPICS_PROMPT.format(title=title or "(sem título)",
                                instructions=instructions.strip() or "(nenhuma)")
    if context:
        head += "\n\n" + context
    if taste:
        head += "\n\n" + taste
    return head + "\n\n" + "\n\n".join(blocks)


def parse_topics(answer: TopicsAnswer, peaks: list[int]) -> list[Topic]:
    chosen = []
    for c in answer.cortes:
        if not c.manter or not 0 <= c.pico < len(peaks) or c.fim <= c.inicio:
            continue
        peak = min(max(float(peaks[c.pico]), c.inicio + MIN_PRE_ROLL), c.fim - MIN_POST_ROLL)
        chosen.append(Topic(peak, float(c.inicio), float(c.fim), c.motivo, c.historia))
    chosen.sort(key=lambda t: t.start)
    merged: list[Topic] = []
    for t in chosen:  # picos no mesmo assunto viram um corte só
        if merged and t.start < merged[-1].end:
            merged[-1].end = max(merged[-1].end, t.end)
            merged[-1].story = merged[-1].story or t.story
        else:
            merged.append(t)
    return merged


async def choose_topics(cfg, title: str, words: list[dict], peaks: list[int],
                        instructions: str, ask=ask_json, db=None, context: str = "") -> list[Topic]:
    if not peaks:
        return []
    prompt = build_topics_prompt(title, words, peaks, instructions, taste_block(db), context)
    answer = await ask(cfg, prompt, TopicsAnswer, db=db)
    return parse_topics(answer, peaks)

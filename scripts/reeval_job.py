"""Devolve à fila de avaliação os trechos de um job rejeitados pela IA, para reavaliar com o prompt novo.

Os caminhos de vídeo no banco são do container (/data/media/...): rode dentro dele.
scripts/ não faz parte da imagem: copie o script para dentro e rode:
    docker compose cp scripts/reeval_job.py app:/tmp/reeval_job.py
    docker compose exec app python /tmp/reeval_job.py <job_id> [/data/liveclips.db]
"""
from __future__ import annotations

import sys

from liveclips.core.db import DB
from liveclips.core.models import State


def main(job_id: int, db_path: str) -> None:
    db = DB(db_path)
    n = 0
    for c in db.job_candidates(job_id):
        if c.state is State.REJECTED_AI:
            c.state, c.reason = State.DETECTED, None
            db.update(c)
            n += 1
    if n:  # sem trecho devolvido, o estado do job não muda
        db.update_job(job_id, state="evaluating")  # o job volta a postar o resumo quando acabar
    print(f"{n} trecho(s) do job {job_id} voltaram para a fila")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    main(int(sys.argv[1]), sys.argv[2] if len(sys.argv) == 3 else "/data/liveclips.db")

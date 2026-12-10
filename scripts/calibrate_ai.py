"""Calibra a IA com clipes rotulados (critério de aceite dos prompts).

Uso (a partir da raiz do projeto, com as chaves do Gemini no .env):
    .venv/Scripts/python.exe scripts/calibrate_ai.py data/calibration docs/calibration/labels.csv [min]

labels.csv: cabeçalho `arquivo,esperado`; esperado = bom | ruim.
Sai com código 1 se algum "bom" ficar abaixo do mínimo ou algum "ruim" passar.
"""
from __future__ import annotations

import asyncio
import csv
import os
import sys
from pathlib import Path

from liveclips.ai.calibration import Result, failures
from liveclips.ai.evaluator import AIUnavailable, Evaluator
from liveclips.core.config import load_settings
from liveclips.core.db import DB


def _load_env(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"'))


async def _evaluate(ev: Evaluator, path: Path, tries: int = 6):
    meta = {"platform": "twitch", "channel": "calibracao", "viewers": 0,
            "source": "calibration", "transcript": ""}
    for _ in range(tries):
        try:
            return await ev.evaluate(path, meta)
        except AIUnavailable:
            print("  Gemini indisponível (503/cota); nova tentativa em 60 s…", flush=True)
            await asyncio.sleep(60)
    raise SystemExit("Gemini indisponível depois de várias tentativas")


async def main(folder: Path, labels: Path, min_score: float | None) -> int:
    _load_env()
    cfg = load_settings()
    min_score = cfg.ai_min_score if min_score is None else min_score
    ev = Evaluator(cfg, DB(":memory:"))
    results: list[Result] = []
    for row in csv.DictReader(labels.open(encoding="utf-8")):
        name, expected = row["arquivo"], row["esperado"].strip().lower()
        v = await _evaluate(ev, folder / name)
        results.append(Result(name, expected, v.score, v.safe))
        print(f"{name:<30} esperado={expected:<5} nota={v.score:>4.1f} safe={v.safe!s:<5} "
              f"{v.title!r} | {v.reason}", flush=True)
    bad = failures(results, min_score)
    print(f"\nNota mínima usada: {min_score}")
    for r in bad:
        print(f"❌ {r.arquivo}: esperado {r.esperado}, IA deu {r.score:.1f} (safe={r.safe})")
    print("✅ Tudo como esperado." if not bad else f"{len(bad)} divergência(s).")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    sys.exit(asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2]),
                              float(sys.argv[3]) if len(sys.argv) == 4 else None)))

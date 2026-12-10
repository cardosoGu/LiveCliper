import importlib.util
from pathlib import Path

from factories import make_candidate
from liveclips.core.db import DB
from liveclips.core.models import State

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "reeval_job.py"


def _load_main():
    spec = importlib.util.spec_from_file_location("reeval_job", _PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.main


def test_reeval_devolve_so_rejeitados_do_job(tmp_path):
    path = str(tmp_path / "t.db")
    db = DB(path)
    jid = db.create_job("u", "", None, None)
    other = db.create_job("u2", "", None, None)
    rej = make_candidate(clip_id="r", job_id=jid, state=State.REJECTED_AI, reason="fraco")
    ok = make_candidate(clip_id="o", job_id=jid, state=State.AWAITING_APPROVAL, reason="x")
    out = make_candidate(clip_id="x", job_id=other, state=State.REJECTED_AI, reason="fraco")
    for c in (rej, ok, out):
        db.insert_candidate(c)

    _load_main()(jid, path)

    assert db.get(rej.id).state is State.DETECTED and db.get(rej.id).reason is None
    assert db.get(ok.id).state is State.AWAITING_APPROVAL and db.get(ok.id).reason == "x"
    assert db.get(out.id).state is State.REJECTED_AI
    assert db.get_job(jid)["state"] == "evaluating"
    assert db.get_job(other)["state"] == "queued"


def test_reeval_sem_rejeitados_nao_mexe_no_estado_do_job(tmp_path):
    path = str(tmp_path / "t.db")
    db = DB(path)
    jid = db.create_job("u", "", None, None)
    db.update_job(jid, state="done")
    ok = make_candidate(clip_id="o", job_id=jid, state=State.AWAITING_APPROVAL, reason="x")
    db.insert_candidate(ok)

    _load_main()(jid, path)

    assert db.get_job(jid)["state"] == "done"
    assert db.get(ok.id).state is State.AWAITING_APPROVAL

"""Authorized one-shot orchestration around the unmodified, sealed scoring function."""
from copy import copy
from datetime import datetime
import json

import numpy as np
import pandas as pd

from prepare_blind import CLOUD_PRE, LOCK, OUT, PROTOCOL, RAW_AUDIT, ROOT, SEALED_HASH, b, d, frozen, r
from prepare_blind import sealed_evaluator
from backup_blind import verify_raw


def reject_previous():
    if LOCK.exists():
        raise SystemExit("独占锁已存在，拒绝重复解封")
    if OUT.exists():
        raise SystemExit("正式输出目录已存在，拒绝覆盖")


def run():
    reject_previous()
    plan, model, criteria, seal, _ = frozen()
    source = d.load(RAW_AUDIT)
    receipt = verify_raw()
    raw_by_source = {item["source"]: item["sha256"] for item in receipt}
    assert all(raw_by_source[str(ROOT / rel)] == expected for rel, expected in source["protected_and_source_sha256"].items())
    for rel, expected in source["protected_and_source_sha256"].items():
        assert d.digest(ROOT / rel) == expected, rel
    readiness = source["readiness"]
    sessions = [r.Replay(PROTOCOL, session, 45, session, full_check=True) for session in b.SESSIONS]
    for session in sessions:
        assert session.table.trial.nunique() == 45
        assert session.table.groupby("trial").frame.diff().dropna().eq(100).all()
    provenance = dict(
        protocol_id=b.ID, protocol_sha256=source["protocol_sha256"], seal_sha256=SEALED_HASH,
        sealed_artifacts=seal["files"], user_approval=criteria["user_approval"],
        independent_device_start=readiness["independent_device_start"],
        session_readiness_audit=readiness, audited_inputs=[q.audit for q in sessions],
        formal_anchor_reset="launch_id", frozen_model_review_bit=model.get("eligible_for_seal_review"),
        review_authority="sealed criteria and its explicit user approval",
        raw_integrity_sha256=d.digest(RAW_AUDIT), raw_cloud_receipt_sha256=d.digest(CLOUD_PRE))
    reject_previous()
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("x", encoding="utf-8") as stream:
        json.dump(dict(protocol_id=b.ID, seal_sha256=SEALED_HASH,
                       started_at=datetime.now().astimezone().isoformat()), stream)
    sealed_evaluator.write_once(OUT, sessions, model, criteria, provenance)
    d.save(OUT / "session_readiness_audit.json", readiness)
    extras = []
    for session in sessions:
        same_session = copy(session)
        same_session.table = session.table.assign(launch_id=session.table.actual_session_id)
        q = session.table[["trial", "frame"]].copy()
        q["R0"] = session.design(model["lag_frames"], model["structure"], model["mechanism"])[1]
        q["I0_hat_session_anchor"], q["session_anchor_bias"], *_ = same_session.prediction(model)
        assert np.isfinite(q[["R0", "I0_hat_session_anchor", "session_anchor_bias"]]).all().all()
        extras.append(q)
    data = pd.concat(extras, ignore_index=True)
    with (OUT / "diagnostic_predictions_5ms.csv.gz").open("xb") as stream:
        data.to_csv(stream, index=False, compression="gzip")
    print(f"One-shot scoring completed: {OUT}", flush=True)


if __name__ == "__main__":
    run()


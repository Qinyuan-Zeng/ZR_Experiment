"""Summarize the immutable D-EXT strict T1 replay by cell and phase."""
from pathlib import Path
import sys
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "D-EXT最终辨识"))
import run_final as archive

PHASES = ("accelerate", "cruise", "brake", "startup", "near_zero")


def evaluate(table):
    rows = []
    by_cell = ("role", "target", "speed", "session")
    for key, group in table.groupby(list(by_cell), sort=True):
        role, target, speed, session = key
        info = dict(dataset="4mmps_diagnostic" if role == "boundary" else "in_domain",
                    target_pulse=target, speed_mm_s=speed, session=f"S{session}",
                    attempts=group.trace.nunique())
        for label in ("motion", *PHASES):
            points = group if label == "motion" else group.loc[group.phase.eq(label)]
            prediction = points.T1_strict
            stats = archive.measure(points, prediction, prediction.notna())
            gate = ("insufficient" if not stats["valid"] else
                    "within_B" if stats["rmse"] <= 15 and stats["p95"] <= 30 else "above_B")
            rows.append(dict(info, phase=label, metric_budget=gate, **stats))
    result = pd.DataFrame(rows)
    return result.rename(columns={"expected": "expected_points", "valid": "strict_points",
                                  "trials": "trials_with_valid_points", "rmse": "rmse_raw",
                                  "mae": "mae_raw", "p95": "p95_abs_raw", "bias": "bias_raw",
                                  "max_abs": "max_abs_raw", "max_trial": "max_abs_trial",
                                  "repeat_bias_sd": "repeat_bias_sd_raw"})


def main():
    grid = archive.load_grid()
    motion = grid.loc[grid.phase.isin(PHASES)]
    domain = motion.loc[motion.role.ne("boundary")]
    cruise = domain.loc[domain.phase.eq("cruise")]
    assert (len(domain), int(domain.T1_strict.notna().sum())) == (3147, 2255)
    check = archive.measure(cruise, cruise.T1_strict, cruise.T1_strict.notna())
    assert (check["valid"], round(check["rmse"], 2), round(check["p95"], 2)) == (2251, 17.56, 32.86)
    out = evaluate(motion)
    assert len(out) == 20 * 6
    assert out.query("phase == 'motion'").attempts.sum() == 27
    out.to_csv(HERE / "D-EXT冻结T1运动严格域_逐会话拆表.csv", index=False, encoding="utf-8-sig")
    # These pooled lines recompute metrics on individual samples, rather than average cell metrics.
    pooled = []
    for keys in (["target"], ["speed"], ["target","speed"]):
        for key, group in cruise.groupby(keys):
            info = dict(zip(keys, key if isinstance(key, tuple) else (key,)))
            pooled.append(dict(group_by="+".join(keys), **info,
                               **archive.measure(group, group.T1_strict, group.T1_strict.notna())))
    pd.DataFrame(pooled).to_csv(HERE / "D-EXT冻结T1匀速_合并会话对照.csv", index=False, encoding="utf-8-sig")
    print("27 traces, 20 cells and all archived aggregate checks passed.")


if __name__ == "__main__":
    main()


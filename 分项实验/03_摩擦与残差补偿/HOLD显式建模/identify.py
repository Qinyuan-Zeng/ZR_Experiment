"""Fit and compare the four predeclared HOLD residual models."""
import numpy as np
import pandas as pd


NAMES = ("H0", "H1", "H2", "H3")
DT = 0.005
# Predeclared absolute P95 tolerance for the development upgrade gate.
P95_TOL = 1.


def design(g, name, tau=1.):
    columns = [np.ones(len(g))]
    if name != "H0":
        columns.append(np.exp(-g.hold_age_s.to_numpy() / tau))
    if name == "H2":
        columns.append((g.target.to_numpy() - 16000) / 4000)
    return np.column_stack(columns)


def fit(data, name):
    g = data.loc[data.valid_hold].copy()
    g["weight"] = 1 / g.groupby("trace").trace.transform("size")
    if name == "H3":
        g["step"] = np.floor(g.hold_age_s / DT + 1e-8).astype(int)
        steps = [0, 10, 20, 40, 70, 100, 150, 200, 300, 400, 600, 800, 1000, 1199]
        table = g.loc[g.step.isin(steps)].groupby(["direction", "target", "step"]).residual.mean()
        nodes = {}
        for (d, x), v in table.groupby(level=[0, 1]):
            t = v.index.get_level_values("step").to_numpy() * DT
            nodes.setdefault(str(d), {})[str(x)] = [t.tolist(), v.to_list()]
        return dict(name=name, nodes=nodes)

    def solve(tau):
        terms = {}
        mse = 0.
        for direction, sub in g.groupby("direction"):
            a = design(sub, name, tau)
            scale = np.sqrt(sub.weight.to_numpy())
            y = sub.residual.to_numpy()
            coef = np.linalg.lstsq(a * scale[:, None], y * scale, rcond=None)[0]
            mse += np.sum(((y - a @ coef) * scale) ** 2)
            terms[str(direction)] = coef.tolist()
        return mse, terms

    tau = None
    if name != "H0":
        tau = float(min(np.geomspace(.02, 30., 161), key=lambda t: solve(t)[0]))
    return dict(name=name, tau_s=tau, coefficients=solve(tau or 1.)[1])


def predict(g, model):
    result = pd.Series(np.nan, index=g.index)
    name = model["name"]
    if name != "H3":
        for sign, sub in g.groupby("direction"):
            coeff = model["coefficients"].get(str(sign))
            if coeff is not None:
                result.loc[sub.index] = design(sub, name, model["tau_s"] or 1.) @ coeff
        return result

    for (sign, target), sub in g.groupby(["direction", "target"]):
        nodes = model["nodes"].get(str(sign), {})
        positions = sorted(map(int, nodes))
        if not positions or target < positions[0] or target > positions[-1]:
            continue
        t = sub.hold_age_s.to_numpy()
        lo = max(p for p in positions if p <= target)
        hi = min(p for p in positions if p >= target)
        left = np.interp(t, *nodes[str(lo)], left=np.nan, right=np.nan)
        if lo == hi:
            result.loc[sub.index] = left
        else:
            right = np.interp(t, *nodes[str(hi)], left=np.nan, right=np.nan)
            result.loc[sub.index] = left + (right-left) * ((target-lo)/(hi-lo))
    return result


def measure(g, prediction, valid, observed="current_raw"):
    e = (g.loc[valid, observed] - prediction.loc[valid]).rename("error")
    group = e.groupby(g.loc[valid, "trace"])
    stats = dict(expected=len(g), valid=len(e), trials=group.ngroups, coverage=len(e)/len(g) if len(g) else None)
    if not len(e):
        return stats
    weights = 1 / group.transform("size").to_numpy()
    order = np.argsort(np.abs(e.to_numpy()))
    cdf = np.cumsum(weights[order])
    p95 = abs(e.iloc[order[np.searchsorted(cdf, .95*cdf[-1])]])
    rms = group.apply(lambda q: np.mean(q*q))
    stats.update(rmse=np.sqrt(rms.mean()), mae=group.apply(lambda q: np.abs(q).mean()).mean(),
                 p95=p95, bias=group.mean().mean(), repeat_bias_sd=group.mean().std(),
                 max_abs=abs(e).max(), max_trial=g.loc[abs(e).idxmax(), "trace"],
                 worst_rmse_trial=rms.idxmax())
    return stats

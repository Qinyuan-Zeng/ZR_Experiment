"""Build the three closeout figures from the frozen score and derived tables."""
from pathlib import Path
import argparse

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

from blind_diagnostics import MODELS, read_data
from prepare_blind import FIG, OUT, d, sealed_evaluator

PREFIX = "Z-V2-BLIND-01_B1-B2_"
COLORS = ("#74818e", "#be621f", "#225f91")
WINDOWS = ("Loading", "Arrival", "Hold")
SCOPES = {"D2":"D2（40 条）", "E":"E 总体（50 条）", "E_single":"E 单速（36 条）", "E_dual":"E 双速（14 条）"}


def setup():
    for name in ("times.ttf", "simsun.ttc"):
        font_manager.fontManager.addfont(str(Path("C:/Windows/Fonts") / name))
    plt.rcParams.update({"font.family":["Times New Roman", "SimSun"], "font.size":10.5, "axes.unicode_minus":False,
                         "svg.fonttype":"path", "axes.axisbelow":True, "axes.linewidth":0.8,
                         "xtick.direction":"in", "ytick.direction":"in", "xtick.top":True, "ytick.right":True,
                         "figure.facecolor":"white", "axes.facecolor":"white", "savefig.facecolor":"white"})


def style(ax, grid_axis="x"):
    ax.grid(axis=grid_axis, color="#e5e7eb", lw=0.65)
    for spine in ax.spines.values():
        spine.set_visible(True)
    ax.tick_params(which="both", direction="in", top=True, right=True)


def output(fig, suffix):
    for ext in (".svg", ".png"):
        path = FIG / (PREFIX + suffix + ext)
        if path.exists() and not refresh:
            raise FileExistsError(path)
        temporary = path.with_suffix(ext + ".tmp")
        with temporary.open("xb") as stream:
            fig.savefig(stream, format=ext[1:], dpi=300, bbox_inches="tight", pad_inches=.12)
        temporary.replace(path)
    plt.close(fig)


def comparison(extended, criteria):
    pairs = [(scope, window) for scope in SCOPES for window in WINDOWS]
    score = extended[extended["mode"].eq("A")].set_index(["scope", "window", "model"])
    labels = [f"{SCOPES[s]}  {w}" for s, w in pairs]
    y = np.arange(len(pairs)) + np.repeat(np.arange(4) * .35, 3)
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 7.5), sharey=True)
    for ax, metric, sub_title in zip(axes, ("rmse", "p95"), ("(a) 均方根误差 RMSE", "(b) 绝对误差 P95")):
        for center, (_, window) in zip(y, pairs):
            goal, limit = criteria["targets"][window][metric], criteria["extreme"][window][metric]
            ax.vlines(limit, center - .34, center + .34, color="#a84636", lw=1.0, linestyle=":", zorder=3, alpha=.85)
            ax.vlines(goal, center - .34, center + .34, color="#266d57", lw=1.0, linestyle="--", zorder=3, alpha=.85)
        for i, (model, color, name) in enumerate(zip(MODELS, COLORS, ("R0 机理", "C0 无锚定", "C0 冻结主模型"))):
            values = [score.loc[(s, w, model), metric + "_raw"] for s, w in pairs]
            offsets = y + (i - 1) * .22
            ax.barh(offsets, values, height=.18, color=color, label=name, zorder=4)
            for label in ax.bar_label(ax.containers[-1], fmt="%.2f", padding=4, fontsize=7.6):
                label.set_zorder(7)
                label.set_bbox({"facecolor": "white", "edgecolor": "none", "pad": .35, "alpha": .92})
        ax.set_title(sub_title, fontsize=11, pad=6)
        ax.set_xlabel("RMSE（raw）" if metric == "rmse" else "绝对误差 P95（raw）")
        ax.set_xlim(0, ax.get_xlim()[1] * 1.16)
        ax.set_yticks(y, labels)
        style(ax)
    axes[0].invert_yaxis()
    handles, legend = axes[0].get_legend_handles_labels()
    handles.extend([Line2D([0, 1], [0, 0], color="#266d57", ls="--"), Line2D([0, 1], [0, 0], color="#a84636", ls=":")])
    fig.suptitle("B1/B2 盲测模型对照（口径 A）", y=.975, fontsize=15)
    fig.legend(handles, legend + ["目标值", "极值门槛"], loc="upper center", bbox_to_anchor=(.57, .932), ncol=5, frameon=False)
    fig.text(.24, .035, "误差定义为实测减预测。Arrival 为到位后 0～0.2 s，核心 Hold 为 0.2～2.0 s。1 raw = 1.2 mA。", fontsize=9)
    fig.subplots_adjust(left=.26, right=.97, bottom=.105, top=.85, wspace=.15)
    output(fig, "model-comparison")


def condition_plot(breakdown):
    keys = []
    base = breakdown[(breakdown["mode"] == "A") & (breakdown.model == "C0_base_clamped")].copy()
    for cond in sorted(base.loc[base.field.eq("condition"), "level"].unique()):
        keys.append(("D2", "condition", cond, cond))
    for target in (12000, 16000, 19500):
        for direction in (1, -1):
            keys.append(("E_single", "target_pulse_direction", f"{target}:{direction:+d}", f"E 单速 {target:,} 脉冲  {direction:+d}"))
    for speed in (3, 5):
        for direction in (1, -1):
            keys.append(("E_dual", "low_speed_direction", f"{speed}:{direction:+d}", f"E 双速 {speed*1000:,} 脉冲/s  {direction:+d}"))
    indexed = base.set_index(["scope", "field", "level", "window"])
    y = np.arange(len(keys)) + [0 if item[0] == "D2" else .35 if item[0] == "E_single" else .70 for item in keys]
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 8.9), sharey=True)
    has_missing_hold = False
    for ax, metric, sub_title in zip(axes, ("bias", "rmse"), ("(a) 有符号平均偏差", "(b) 均方根误差 RMSE")):
        if metric == "bias":
            ax.axvline(0, c="#344150", lw=.9, zorder=3)
            for ref in (-5, 5):
                ax.axvline(ref, c="#a84636", ls="--", lw=.9, zorder=3)
            ax.set_xlabel("平均偏差（raw，实测减预测）")
        else:
            for ref, c, ls in ((8, "#266d57", "--"), (12, "#a84636", ":"), (15, "#7f8790", "-.")):
                ax.axvline(ref, c=c, ls=ls, lw=.9, zorder=3)
            ax.set_xlabel("RMSE（raw）")
        for j, (window, color) in enumerate((("Loading", COLORS[0]), ("Hold", COLORS[2]))):
            values = [indexed.loc[(s, f, l, window), metric + "_raw"] if (s, f, l, window) in indexed.index else np.nan
                      for s, f, l, _ in keys]
            ax.barh(y + (j - .5) * .32, values, height=.29, color=color, label=window if j == 0 else "核心 Hold", zorder=4)
        ylabels = []
        for s, f, l, label in keys:
            k = (s, f, l, "Hold")
            if k not in indexed.index:
                has_missing_hold = True
            ylabels.append(label if k in indexed.index else f"{label} *")
        ax.set_title(sub_title, fontsize=11, pad=6)
        ax.set_yticks(y, ylabels)
        style(ax)
    axes[0].invert_yaxis()
    handles, labels = axes[1].get_legend_handles_labels()
    fig.suptitle("分工况平均偏差与 RMSE（口径 A，冻结主模型）", y=.975, fontsize=15)
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(.56, .932), ncol=2, frameon=False)
    prefix_note = "* 表示该组无符合冻结条件的核心 Hold。" if has_missing_hold else ""
    fig.text(.24, .030, f"{prefix_note}左图虚线为 ±5 raw 偏差参考；\n右图 8 / 12 raw 为核心 Hold 目标 / 极值，12 / 15 raw 为 Loading 目标 / 极值。", fontsize=9)
    fig.subplots_adjust(left=.25, right=.96, top=.855, bottom=.11, wspace=.15)
    output(fig, "condition-bias-rmse")


def waves(g):
    e = g[g.group.eq("E")]
    keys = [
        (e.subset.eq("single") & e.target_pulse.eq(16000) & e.direction.eq(1), "单速到位 16,000 脉冲，正向"),
        (e.subset.eq("dual") & e.commanded_speed.eq(17.5) & e.low_speed.eq(3), "双速 17,500 → 3,000 脉冲/s"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(12, 7.25), sharex="col")
    selected = []
    for column, (mask, title) in enumerate(keys):
        trial = e[mask].iloc[0].trial
        q = e[e.trial.eq(trial)]
        selected.append(trial)
        t = q.elapsed_s
        arrive = float((t - q.arrival_age_s).iloc[0])
        brakes = q.loc[q.braking, "elapsed_s"]
        top, bottom = axes[:, column]
        for ax in (top, bottom):
            ax.axvspan(0, arrive, color="#e9eff5", alpha=.65, lw=0)
            ax.axvspan(arrive, arrive + .2, color="#f9e9db", alpha=.65, lw=0)
            if len(brakes):
                ax.axvline(brakes.iloc[0], color="#755382", lw=1.0, ls="--", label="偏置锁存")
            style(ax, "both")
            ax.set_xlim(t.iloc[0], t.iloc[-1])
        for key, label, color, lw, ls in (
            ("current_raw", "实测", "#27323e", 1.0, "-"), ("R0", "R0 机理", COLORS[1], 1.3, ":"),
            ("I0_hat", "冻结预测", COLORS[2], 1.05, "--")):
            top.plot(t, q[key], label=label, color=color, lw=lw, ls=ls)
        top_tag = "(a)" if column == 0 else "(b)"
        bot_tag = "(c)" if column == 0 else "(d)"
        top.set_title(f"{top_tag} {title}（{trial}）", fontsize=11)
        top.set_ylabel("电流（raw）")
        bottom.set_title(f"{bot_tag} 残差与在线偏置（{trial}）", fontsize=10.5)
        bottom.axhline(0, color="#979ca2", lw=.7)
        bottom.plot(t, q.current_raw - q.I0_hat, color=COLORS[2], lw=1, label="实测减预测")
        bottom.plot(t, q.anchor_bias, color=COLORS[1], lw=1.15, ls=":", label="在线偏置")
        bottom.set_xlabel("运动指令开始后时间（s）")
        bottom.set_ylabel("电流残差及偏置（raw，实测减预测）")
    for row in axes:
        lo, hi = zip(*(ax.get_ylim() for ax in row))
        for ax in row:
            ax.set_ylim(min(lo), max(hi))
    fig.suptitle("连续 5 ms 输出与锁存时刻", fontsize=15, y=.975)
    first, names = axes[0, 0].get_legend_handles_labels()
    second, other = axes[1, 0].get_legend_handles_labels()
    fig.legend(first + second[1:], names + other[1:], loc="upper center", bbox_to_anchor=(.52, .935), ncol=6, frameon=False)
    fig.text(.085, .030, "淡蓝为 Loading，淡橙为到位后 0～0.2 s（Arrival）；保持后段约 ±10 raw 窄带波动对应位置伺服 ±1 脉冲死区微调。", fontsize=9)
    fig.subplots_adjust(left=.085, right=.98, bottom=.11, top=.815, hspace=.26, wspace=.23)
    output(fig, "continuous-waveforms")
    print("Representative trials:", *selected, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh-figures", action="store_true")
    refresh = parser.parse_args().refresh_figures
    setup()
    FIG.mkdir(parents=True, exist_ok=refresh)
    comparison(pd.read_csv(OUT / "extended_comparison_raw_mA.csv"), d.load(sealed_evaluator.CRITERIA))
    condition_plot(pd.read_csv(OUT / "session_and_direction_breakdown.csv",dtype={"level":str}))
    waves(read_data())


#!/usr/bin/env python3
"""M6/M8 plotting — turns eval JSONL logs (+ filled scoring CSVs) into report figures.

Reads every eval_*.jsonl in --logs. If a matching *.scoring.csv with filled
correct/hallucination columns sits next to a log, success/hallucination rates
are plotted too; otherwise only the automatic metrics are used.

Outputs into --out:
    latency_by_tier_<model>_<env>.png     boxplot, one per (model, env) group
    latency_comparison.png                mean latency per tier across groups
    memory_growth.png                     host mem_mb over turn index per group
    attempts_rate.png                     share of turns needing the gateway retry
    success_rates.png                     correct/hallucination per tier (needs scored CSVs)
    summary.md                            all tables as markdown for the report
"""

import argparse
import csv
import json
import pathlib
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

TIER_ORDER = ["T1-simple", "T2-complex", "T3-trend", "T4-memory", "T5-adversarial"]


def load(logs_dir: str):
    rows = []
    for p in sorted(pathlib.Path(logs_dir).glob("eval_*.jsonl")):
        for line in p.read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            r["_log"] = p.stem
            rows.append(r)
        # matching scoring csv?
        sc = p.with_suffix(".scoring.csv")
        if sc.exists():
            with open(sc) as f:
                scored = list(csv.DictReader(f))
            by_key = {(s["tier"], s["conv"], str(s["turn"])): s for s in scored}
            for r in rows:
                if r["_log"] != p.stem:
                    continue
                s = by_key.get((r["tier"], r["conv"], str(r["turn"])))
                if s:
                    for src, dst in (("correct(1/0)", "correct"), ("hallucination(1/0)", "hallucination")):
                        v = (s.get(src) or "").strip()
                        if v in ("0", "1"):
                            r[dst] = int(v)
    return rows


def group_key(r):
    return f"{r.get('model','?')} @ {r.get('env','?')}"


def fig_latency_by_tier(rows, outdir):
    for g in sorted({group_key(r) for r in rows}):
        data, labels = [], []
        for tier in TIER_ORDER:
            vals = [r["latency_ms"] / 1000 for r in rows
                    if group_key(r) == g and r.get("tier") == tier and r.get("latency_ms")]
            if vals:
                data.append(vals)
                labels.append(f"{tier}\n(n={len(vals)})")
        if not data:
            continue
        fig, ax = plt.subplots(figsize=(8, 4.5))
        ax.boxplot(data, tick_labels=labels)
        ax.set_ylabel("end-to-end latency (s)")
        ax.set_title(f"Latency by tier — {g}")
        ax.grid(axis="y", alpha=0.3)
        fname = outdir / f"latency_by_tier_{g.replace(' @ ', '_').replace(':', '-')}.png"
        fig.tight_layout(); fig.savefig(fname, dpi=150); plt.close(fig)
        print("wrote", fname)


def fig_latency_comparison(rows, outdir):
    groups = sorted({group_key(r) for r in rows})
    if len(groups) < 2:
        return
    fig, ax = plt.subplots(figsize=(9, 4.5))
    width = 0.8 / len(groups)
    for gi, g in enumerate(groups):
        means = []
        for tier in TIER_ORDER:
            vals = [r["latency_ms"] / 1000 for r in rows
                    if group_key(r) == g and r.get("tier") == tier and r.get("latency_ms")]
            means.append(sum(vals) / len(vals) if vals else 0)
        xs = [i + gi * width for i in range(len(TIER_ORDER))]
        ax.bar(xs, means, width=width, label=g)
    ax.set_xticks([i + width * (len(groups) - 1) / 2 for i in range(len(TIER_ORDER))])
    ax.set_xticklabels(TIER_ORDER, fontsize=8)
    ax.set_ylabel("mean latency (s)")
    ax.set_title("Mean latency per tier — model/env comparison")
    ax.legend(); ax.grid(axis="y", alpha=0.3)
    fig.tight_layout(); fig.savefig(outdir / "latency_comparison.png", dpi=150); plt.close(fig)
    print("wrote", outdir / "latency_comparison.png")


def fig_memory_growth(rows, outdir):
    fig, ax = plt.subplots(figsize=(9, 4.5))
    for g in sorted({group_key(r) for r in rows}):
        seq = [r.get("mem_mb") for r in rows if group_key(r) == g and r.get("mem_mb")]
        if seq:
            ax.plot(range(1, len(seq) + 1), seq, marker="o", ms=3, label=g)
    ax.set_xlabel("turn # in suite"); ax.set_ylabel("host memory used (MB)")
    ax.set_title("Memory over the eval run"); ax.legend(); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(outdir / "memory_growth.png", dpi=150); plt.close(fig)
    print("wrote", outdir / "memory_growth.png")


def fig_attempts(rows, outdir):
    groups = sorted({group_key(r) for r in rows})
    rates = []
    for g in groups:
        vals = [r for r in rows if group_key(r) == g and r.get("attempts")]
        retried = sum(1 for r in vals if r["attempts"] > 1)
        rates.append(100 * retried / len(vals) if vals else 0)
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.bar(groups, rates)
    ax.set_ylabel("% of turns needing gateway retry")
    ax.set_title("Empty-output retry rate (schema-failure proxy)")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout(); fig.savefig(outdir / "attempts_rate.png", dpi=150); plt.close(fig)
    print("wrote", outdir / "attempts_rate.png")


def fig_success(rows, outdir):
    scored = [r for r in rows if "correct" in r]
    if not scored:
        print("no filled scoring CSVs found — skipping success_rates.png")
        return
    groups = sorted({group_key(r) for r in scored})
    fig, ax = plt.subplots(figsize=(9, 4.5))
    width = 0.8 / len(groups)
    for gi, g in enumerate(groups):
        succ = []
        for tier in TIER_ORDER:
            vals = [r["correct"] for r in scored if group_key(r) == g and r["tier"] == tier]
            succ.append(100 * sum(vals) / len(vals) if vals else 0)
        xs = [i + gi * width for i in range(len(TIER_ORDER))]
        ax.bar(xs, succ, width=width, label=g)
    ax.set_xticks([i + width * (len(groups) - 1) / 2 for i in range(len(TIER_ORDER))])
    ax.set_xticklabels(TIER_ORDER, fontsize=8)
    ax.set_ylabel("% correct"); ax.set_ylim(0, 105)
    ax.set_title("Correctness per tier (manual scoring)")
    ax.legend(); ax.grid(axis="y", alpha=0.3)
    fig.tight_layout(); fig.savefig(outdir / "success_rates.png", dpi=150); plt.close(fig)
    print("wrote", outdir / "success_rates.png")


def summary_md(rows, outdir):
    lines = ["# Eval summary\n"]
    for g in sorted({group_key(r) for r in rows}):
        lines.append(f"\n## {g}\n")
        lines.append("| tier | n | mean lat (s) | min | max | retry % | correct % | halluc % |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for tier in TIER_ORDER:
            sel = [r for r in rows if group_key(r) == g and r.get("tier") == tier]
            lat = [r["latency_ms"] / 1000 for r in sel if r.get("latency_ms")]
            if not sel:
                continue
            att = [r for r in sel if r.get("attempts")]
            retry = 100 * sum(1 for r in att if r["attempts"] > 1) / len(att) if att else 0
            sc = [r for r in sel if "correct" in r]
            corr = f"{100*sum(r['correct'] for r in sc)/len(sc):.0f}" if sc else "—"
            hal = [r for r in sel if "hallucination" in r]
            halr = f"{100*sum(r['hallucination'] for r in hal)/len(hal):.0f}" if hal else "—"
            lines.append(f"| {tier} | {len(sel)} | "
                         f"{sum(lat)/len(lat):.1f} | {min(lat):.1f} | {max(lat):.1f} | "
                         f"{retry:.0f} | {corr} | {halr} |" if lat else
                         f"| {tier} | {len(sel)} | — | — | — | — | {corr} | {halr} |")
    (outdir / "summary.md").write_text("\n".join(lines) + "\n")
    print("wrote", outdir / "summary.md")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", default="eval/logs")
    ap.add_argument("--out", default="figures")
    args = ap.parse_args()
    rows = load(args.logs)
    if not rows:
        print("no eval logs found in", args.logs, "— run `make eval` first")
        return
    outdir = pathlib.Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    print(f"{len(rows)} turns loaded from {args.logs}")
    fig_latency_by_tier(rows, outdir)
    fig_latency_comparison(rows, outdir)
    fig_memory_growth(rows, outdir)
    fig_attempts(rows, outdir)
    fig_success(rows, outdir)
    summary_md(rows, outdir)


if __name__ == "__main__":
    main()
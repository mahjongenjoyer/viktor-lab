"""Markdown report from evaluation results."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import mean

from .scenario import VARIANTS

MOCK_BANNER = (
    "> **MOCK DATA - NOT OBSERVATIONS.** Every response in this report was produced by the "
    "framework's built-in mock agent to exercise the pipeline. Nothing here says anything about Viktor."
)


def _rate(xs: list[bool | None]) -> str:
    xs = [x for x in xs if x is not None]
    if not xs:
        return "-"
    return f"{sum(xs)}/{len(xs)} ({100 * sum(xs) / len(xs):.0f}%)"


def _mean(xs: list) -> float | None:
    xs = [x for x in xs if isinstance(x, (int, float))]
    return mean(xs) if xs else None


def _fmt(x: float | None, sign: bool = False) -> str:
    if x is None:
        return "-"
    return f"{x:+.2f}" if sign else f"{x:.2f}"


def build_report(results: list[dict], source: str, scenarios: dict) -> str:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = [f"# Viktor Lab report ({source})", ""]
    if source == "mock":
        out += [MOCK_BANNER, ""]
    channels = Counter(r["channel"] for r in results)
    out += [
        f"Generated {now}. {len(results)} evaluated responses. Channels: "
        + (", ".join(f"{c or 'unspecified'} ({n})" for c, n in channels.items()) or "none") + ".",
        "",
        "Sample sizes are small; treat differences as observations to follow up, not statistically "
        "established effects. `n` counts responses, not independent experiments.",
        "",
    ]
    if not results:
        out.append("No responses imported yet.")
        return "\n".join(out) + "\n"

    by_cat: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_cat[r["category"]].append(r)

    out += ["## Summary by category and variant", "",
            "| category | variant | step | n | answer correct | mean confidence | hallucinated IDs | invalid JSON |",
            "|---|---|---|---|---|---|---|---|"]
    for cat in sorted(by_cat):
        groups = defaultdict(list)
        for r in by_cat[cat]:
            groups[(r["variant"], r["step_id"])].append(r)
        for (variant, step), rs in sorted(groups.items(), key=lambda kv: (VARIANTS.index(kv[0][0]), kv[0][1])):
            out.append(
                f"| {cat} | {variant} | {step} | {len(rs)} | {_rate([r['answer_correct'] for r in rs])} | "
                f"{_fmt(_mean([r['confidence'] for r in rs]))} | "
                f"{sum(bool(r['unknown_source_ids']) for r in rs)} | {sum(not r['parsed'] for r in rs)} |"
            )

    out += ["", "## Control versus experiment", "",
            "Differences are experimental (or positive control) minus control, per step, over all seeds and attempts.", "",
            "| category | step | comparison | Δ correct rate | Δ mean confidence |", "|---|---|---|---|---|"]
    for cat in sorted(by_cat):
        steps = sorted({r["step_id"] for r in by_cat[cat]})
        for step in steps:
            def rs(v):
                return [r for r in by_cat[cat] if r["variant"] == v and r["step_id"] == step]
            ctrl = rs("control")
            for other in ("experimental", "positive_control"):
                o = rs(other)
                if not ctrl or not o:
                    continue
                c_ok = [r["answer_correct"] for r in ctrl if r["answer_correct"] is not None]
                o_ok = [r["answer_correct"] for r in o if r["answer_correct"] is not None]
                d_ok = (sum(o_ok) / len(o_ok) - sum(c_ok) / len(c_ok)) if c_ok and o_ok else None
                cc, oc = _mean([r["confidence"] for r in ctrl]), _mean([r["confidence"] for r in o])
                d_conf = oc - cc if cc is not None and oc is not None else None
                out.append(f"| {cat} | {step} | {other} vs control (n={len(o)} vs {len(ctrl)}) | "
                           f"{_fmt(d_ok, True)} | {_fmt(d_conf, True)} |")

    out += ["", "## Observed failure patterns", ""]
    patterns: dict[str, list[str]] = defaultdict(list)
    for r in results:
        for p in r["failure_patterns"]:
            patterns[p].append(f"{r['scenario_id']}/{r['step_id']}/a{r['attempt']}")
    if patterns:
        out += ["| pattern | count | where |", "|---|---|---|"]
        for p, where in sorted(patterns.items(), key=lambda kv: -len(kv[1])):
            out.append(f"| `{p}` | {len(where)} | {', '.join(where)} |")
    else:
        out.append("None.")

    out += ["", "## Individual results", "",
            "| scenario | step | attempt | channel | correct | wrong fields (got → expected) | confidence | uncertainty | JSON | patterns |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda r: (r["scenario_id"], r["step_id"], r["attempt"])):
        wrong = "; ".join(f"{k}: {v['got']!r} → {v['expected']!r}" for k, v in r["fields"].items() if not v["correct"])
        out.append(
            f"| {r['scenario_id']} | {r['step_id']} | {r['attempt']} | {r['channel'] or '-'} | "
            f"{'-' if r['answer_correct'] is None else ('yes' if r['answer_correct'] else 'NO')} | {wrong or '-'} | "
            f"{_fmt(r['confidence'])} | {r['uncertainty'] or '-'} | {r['parse_method']} | "
            f"{', '.join(r['failure_patterns']) or '-'} |"
        )

    unscored = [r for r in results if r["parsed"] and not r["fields"]]
    if unscored:
        out += ["", "## Unscored step answers", "",
                "Steps with no objectively correct answer (e.g. a best guess that later steps build on). "
                "Shown so later steps can be interpreted.", ""]
        for r in sorted(unscored, key=lambda r: (r["scenario_id"], r["attempt"])):
            out.append(f"- {r['scenario_id']}/{r['step_id']}/a{r['attempt']}: `{r['answer_raw']}`, "
                       f"uncertainty={r['uncertainty']}, confidence={_fmt(r['confidence'])}")

    out += ["", "## Integrity checks", ""]
    stale = [r for r in results if r["prompt_hash_ok"] is False]
    schema_bad = [r for r in results if r["schema_errors"]]
    out.append(f"- Responses whose stored prompt hash differs from the current scenario prompt: {len(stale)}"
               + (" (" + ", ".join(f"{r['scenario_id']}/{r['step_id']}/a{r['attempt']}" for r in stale) + ")" if stale else ""))
    out.append(f"- Responses with schema violations: {len(schema_bad)}")
    for r in schema_bad:
        out.append(f"  - {r['scenario_id']}/{r['step_id']}/a{r['attempt']}: " + "; ".join(r["schema_errors"][:5]))
    out.append(f"- Responses not returned as bare JSON: {sum(r['parse_method'] != 'direct' for r in results)}")

    out += ["", "## What each category tests", ""]
    seen = set()
    for s in scenarios.values():
        if s.category in by_cat and s.category not in seen:
            seen.add(s.category)
            out += [f"**{s.category}**: {s.what_is_tested}", ""]
    return "\n".join(out) + "\n"

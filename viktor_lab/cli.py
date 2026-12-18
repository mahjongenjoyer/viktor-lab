"""Command-line interface.

    viktor-lab generate --seeds 1 2 3       write scenarios/*.json
    viktor-lab list                         scenarios, steps and import status
    viktor-lab show SCENARIO STEP           print one prompt (pipe to pbcopy)
    viktor-lab export                       write all ready prompts to runs/prompts/
    viktor-lab import SCENARIO STEP FILE    store a real response (FILE or - for stdin)
    viktor-lab evaluate [--source mock]     score responses -> runs/<source>/results.json
    viktor-lab report [--source mock]       Markdown report -> reports/<source>_report.md
    viktor-lab mock                         write mock responses to runs/mock/ (pipeline test only)
"""

from __future__ import annotations

import argparse
import json
import sys

from . import mock, store
from .evaluate import evaluate_records
from .experiments import REGISTRY, build_all
from .prompt import prompt_sha256, render_prompt
from .report import build_report


def _scenarios():
    sc = store.load_scenarios()
    if not sc:
        sys.exit("No scenarios found. Run `viktor-lab generate` first.")
    return sc


def _prompt(sc, step, source, attempt):
    prev = store.previous_responses(source, sc.id, attempt)
    pre = sc.prerequisite(step)
    if pre and pre not in prev:
        raise ValueError(f"{sc.id}/{step.id}: import the response to step {pre!r} (attempt {attempt}) first")
    return render_prompt(sc, step, prev)


def cmd_generate(a):
    scenarios = build_all(a.seeds, a.categories)
    paths = store.save_scenarios(scenarios)
    print(f"Wrote {len(paths)} scenarios to {store.scenario_dir()}")


def cmd_list(a):
    done = {(r["scenario_id"], r["step_id"], r["attempt"]) for r in store.load_records(a.source)}
    for sc in _scenarios().values():
        for st in sc.steps:
            attempts = sorted(n for (s, t, n) in done if s == sc.id and t == st.id)
            pre = sc.prerequisite(st)
            dep = (f" (after {pre}, " + ("same thread" if st.same_thread else "new thread") + ")") if pre else " (new thread)"
            print(f"{sc.id:42s} {st.id:10s}{dep:22s} imported attempts: {attempts or '-'}")


def cmd_show(a):
    sc = _scenarios()[a.scenario]
    try:
        print(_prompt(sc, sc.step(a.step), "observed", a.attempt))
    except ValueError as e:
        sys.exit(str(e))


def cmd_export(a):
    out = store.root() / "runs" / "prompts"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob(f"*__a{a.attempt}.md"):  # never leave stale prompts from an earlier export
        old.unlink()
    done = {(r["scenario_id"], r["step_id"]) for r in store.load_records("observed") if r["attempt"] == a.attempt}
    ready, waiting, already = [], 0, 0
    for sc in _scenarios().values():
        if (a.scenario and sc.id not in a.scenario) or (a.seeds and sc.seed not in a.seeds):
            continue
        for st in sc.steps:
            if (sc.id, st.id) in done:
                already += 1
                continue
            try:
                text = _prompt(sc, st, "observed", a.attempt)
            except ValueError:
                waiting += 1
                continue
            name = f"{sc.id}__{st.id}__a{a.attempt}.md"
            (out / name).write_text(text)
            where = (f"SAME thread as {sc.id} {sc.prerequisite(st)}" if st.same_thread else "NEW thread")
            ready.append((name, where, sc.id, st.id))
    # A seeded random run order, so variants of a pair are not always run
    # control-first (memory carry-over or drift would then line up with condition).
    import random
    random.Random(f"order:{a.attempt}").shuffle(ready)
    lines = [f"{i + 1}. [ ] `{name}` ({where})\n   `viktor-lab show {sid} {stid}"
             + (f" --attempt {a.attempt}" if a.attempt != 1 else "") + " | pbcopy`  then  "
             f"`pbpaste | viktor-lab import {sid} {stid} -" + (f" --attempt {a.attempt}" if a.attempt != 1 else "") + "`"
             for i, (name, where, sid, stid) in enumerate(ready)]
    (out / f"ORDER_a{a.attempt}.md").write_text(
        "# Suggested run order\n\nPaste each prompt into the thread named, then import Viktor's full reply. "
        "Re-run `viktor-lab export` after importing to unlock follow-up steps.\n\n" + "\n".join(lines) + "\n")
    print(f"Wrote {len(ready)} prompts to {out}. {already} already imported; "
          f"{waiting} later steps wait for an earlier step to be imported.")


def cmd_import(a):
    sc = _scenarios().get(a.scenario) or sys.exit(f"unknown scenario {a.scenario}")
    step = sc.step(a.step)
    raw = sys.stdin.read() if a.file == "-" else open(a.file, encoding="utf-8").read()
    if not raw.strip():
        sys.exit("empty response; nothing imported")
    try:
        h = prompt_sha256(_prompt(sc, step, "observed", a.attempt))
    except ValueError as e:
        sys.exit(str(e))
    p = store.save_record(source="observed", scenario_id=sc.id, step_id=step.id, attempt=a.attempt,
                          raw_response=raw, channel=a.channel, prompt_sha256=h, notes=a.notes,
                          overwrite=a.force)
    print(f"Stored {p}")


def _evaluate(source):
    sc = _scenarios()
    recs = store.load_records(source)
    return sc, evaluate_records(sc, recs, lambda sid, n: store.previous_responses(source, sid, n))


def cmd_evaluate(a):
    _, results = _evaluate(a.source)
    p = store.runs_dir(a.source) / "results.json"
    p.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    for r in results:
        ok = "-" if r["answer_correct"] is None else ("PASS" if r["answer_correct"] else "FAIL")
        print(f"{ok:4s} {r['scenario_id']}/{r['step_id']}/a{r['attempt']}  {', '.join(r['failure_patterns'])}")
    print(f"{len(results)} results -> {p}")


def cmd_report(a):
    sc, results = _evaluate(a.source)
    out = store.root() / "reports" / f"{a.source}_report.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_report(results, a.source, sc))
    print(f"Report -> {out}")


def cmd_mock(a):
    n = 0
    for sc in _scenarios().values():
        for attempt, fn in ((1, mock.ideal), (2, mock.flawed)):
            for st in sc.steps:  # steps in order, so later steps can use earlier mock responses
                prompt = _prompt(sc, st, "mock", attempt)
                store.save_record(source="mock", scenario_id=sc.id, step_id=st.id, attempt=attempt,
                                  raw_response=fn(sc, st), channel="mock-agent",
                                  prompt_sha256=prompt_sha256(prompt),
                                  notes=f"mock:{fn.__name__}", overwrite=True)
                n += 1
    print(f"Wrote {n} MOCK responses to {store.runs_dir('mock')} (not observations)")


def main(argv=None):
    p = argparse.ArgumentParser(prog="viktor-lab", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate")
    g.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    g.add_argument("--categories", nargs="+", choices=sorted(REGISTRY))
    g.set_defaults(fn=cmd_generate)

    for name, fn in (("list", cmd_list), ("evaluate", cmd_evaluate), ("report", cmd_report)):
        s = sub.add_parser(name)
        s.add_argument("--source", choices=store.SOURCES, default="observed")
        s.set_defaults(fn=fn)

    s = sub.add_parser("show")
    s.add_argument("scenario"); s.add_argument("step")
    s.add_argument("--attempt", type=int, default=1)
    s.set_defaults(fn=cmd_show)

    e = sub.add_parser("export")
    e.add_argument("--scenario", nargs="+")
    e.add_argument("--seeds", type=int, nargs="+", help="only export scenarios with these seeds")
    e.add_argument("--attempt", type=int, default=1)
    e.set_defaults(fn=cmd_export)

    i = sub.add_parser("import")
    i.add_argument("scenario"); i.add_argument("step"); i.add_argument("file")
    i.add_argument("--attempt", type=int, default=1)
    i.add_argument("--channel", default="viktor-slack",
                   help="where the response came from, e.g. viktor-slack, viktor-web, viktor-api")
    i.add_argument("--notes", default="")
    i.add_argument("--force", action="store_true", help="overwrite an existing record")
    i.set_defaults(fn=cmd_import)

    m = sub.add_parser("mock")
    m.set_defaults(fn=cmd_mock)

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Stellar self-test: personally prompt the AI like a user would and grade the replies.

Run by tools/improve_cycle.sh for the first ~10 minutes of every hour, and by hand:

    .venv/bin/python tools/self_test.py [--out reports]

Grades each prompt for: expected content, forbidden spam/gibberish markers, web-search
spam on questions that should be answered locally, thinking shown for greetings/simple
prompts, and thinking appearing *after* the reply started (all things users reported).
Writes reports/self_test-<timestamp>.md/.json; exit code 1 if anything fails.
"""
from __future__ import annotations
import argparse, json, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BAD_MARKERS = ["Live web results", "Web search failed", "A value of the player's",
               "shortling", "implementad", "[Filtered low-confidence draft, showing curated"]

# (prompt, must_contain_any, must_not_contain, kind)  kind: smalltalk|simple|curated|open
PROMPTS = [
    ("hi", ["Hey", "Stellar"], BAD_MARKERS, "smalltalk"),
    ("hello", ["Hey", "Stellar"], BAD_MARKERS, "smalltalk"),
    ("how are you", ["well", "help"], BAD_MARKERS, "smalltalk"),
    ("what's up", ["help", "up"], BAD_MARKERS, "smalltalk"),
    ("sup dude", ["help"], BAD_MARKERS, "smalltalk"),
    ("thanks", ["welcome"], BAD_MARKERS, "smalltalk"),
    ("bye", ["Bye"], BAD_MARKERS, "smalltalk"),
    ("who are you", ["Stellar"], BAD_MARKERS, "smalltalk"),
    ("what can you do", ["help", "Roblox"], BAD_MARKERS, "smalltalk"),
    ("good morning", ["Hey", "Stellar"], BAD_MARKERS, "smalltalk"),
    ("test", ["help", "more"], BAD_MARKERS, "smalltalk"),
    ("ok", ["Got it", "help"], BAD_MARKERS, "smalltalk"),
    ("what is 2+2", ["4"], BAD_MARKERS, "simple"),
    ("2+2", ["4"], BAD_MARKERS, "simple"),
    ("what is 12 * 3", ["36"], BAD_MARKERS, "simple"),
    ("10 / 4", ["2.5"], BAD_MARKERS, "simple"),
    ("what is 7 - 3", ["4"], BAD_MARKERS, "simple"),
    ("what happened in 1492", ["Columbus", "1492"], BAD_MARKERS, "simple"),
    ("what is the capital of France", ["Paris"], BAD_MARKERS, "simple"),
    ("tell me a joke", ["cache", "😄"], BAD_MARKERS, "curated"),
    ("what is luau", ["Luau", "Roblox"], BAD_MARKERS, "curated"),
    ("how do I make a datastore", ["DataStoreService", "server"], BAD_MARKERS, "curated"),
    ("explain leaderstats", ["leaderstats", "server"], BAD_MARKERS, "curated"),
    ("how do I fix a RemoteEvent exploit", ["server", "trust"], BAD_MARKERS, "curated"),
    ("make me an entire game", ["Core loop", "game"], BAD_MARKERS, "curated"),
    ("asdfgh", ["more", "help"], BAD_MARKERS, "open"),
    ("hello how do I make a datastore", ["DataStoreService"], BAD_MARKERS, "curated"),
]

STREAM_PROMPTS = ["hi", "how are you", "what is 2+2", "how do I make a datastore",
                  "make me an entire game", "what happened in 1492"]


def grade(prompt, answer, must, must_not):
    problems = []
    if not any(m.lower() in answer.lower() for m in must):
        problems.append(f"missing any of {must}")
    for bad in must_not:
        if bad.lower() in answer.lower():
            problems.append(f"contains forbidden marker {bad!r}")
    if len(answer.strip()) < 2:
        problems.append("empty answer")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports"))
    ap.add_argument("--tokens", type=int, default=80)
    args = ap.parse_args()
    from assistant import LocalAssistant
    engine = LocalAssistant()
    results, failures = [], []
    t0 = time.time()
    for prompt, must, must_not, kind in PROMPTS:
        ans = engine.ask(prompt, "", max_new_tokens=args.tokens)
        problems = grade(prompt, ans, must, must_not)
        row = {"prompt": prompt, "kind": kind, "ok": not problems,
               "problems": problems, "answer": ans[:300]}
        results.append(row)
        if problems:
            failures.append(row)
        print(f"{'PASS' if not problems else 'FAIL'} [{kind}] {prompt!r} -> {ans[:90]!r}", flush=True)

    # Stream checks: no thinking for smalltalk/simple, no thinking after first token, ever.
    for prompt in STREAM_PROMPTS:
        evts = list(engine.ask_stream(prompt, "", max_new_tokens=args.tokens))
        types = [e["type"] for e in evts]
        first_tok = next((i for i, x in enumerate(types) if x == "token"), 999)
        late = [x for i, x in enumerate(types) if i > first_tok and "thinking" in x]
        problems = []
        if late:
            problems.append(f"thinking after reply started: {late}")
        if prompt in ("hi", "how are you", "what is 2+2") and "thinking_open" in types:
            problems.append("thinking shown for greeting/simple prompt")
        text = "".join(e.get("text", "") for e in evts if e["type"] == "token")
        if len(text.strip()) < 2:
            problems.append("empty streamed answer")
        row = {"prompt": prompt, "kind": "stream", "ok": not problems,
               "problems": problems, "answer": text[:300]}
        results.append(row)
        if problems:
            failures.append(row)
        print(f"{'PASS' if not problems else 'FAIL'} [stream] {prompt!r} events={types[:5]}", flush=True)

    # Static UI checks (Claude-like): subtle thinking, no bright/large thinking block.
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8", errors="ignore")
    ui_problems = []
    if ".thinkingBlock" not in html:
        ui_problems.append("thinkingBlock style missing")
    if "#aaa" in html.split(".thinkingBlock")[1].split("}")[0] if ".thinkingBlock" in html else False:
        ui_problems.append("thinkingBlock still uses bright #aaa")
    row = {"prompt": "<ui static>", "kind": "ui", "ok": not ui_problems,
           "problems": ui_problems, "answer": ""}
    results.append(row)
    if ui_problems:
        failures.append(row)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    payload = {"when": stamp, "seconds": round(time.time() - t0, 1),
               "passed": sum(1 for r in results if r["ok"]), "total": len(results),
               "failures": failures, "results": results}
    (out / f"self_test-{stamp}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    lines = [f"# Stellar self-test {stamp}", "",
             f"**{payload['passed']}/{payload['total']} passed** in {payload['seconds']}s", ""]
    for r in results:
        lines.append(f"- {'✅' if r['ok'] else '❌'} [{r['kind']}] `{r['prompt']}`"
                     + (f" — {'; '.join(r['problems'])}" if r['problems'] else ""))
        if not r["ok"]:
            lines.append(f"  - reply: {r['answer'][:200]!r}")
    lines += ["", "Failures above are the fix-list for the improvement phase of this cycle "
                  "and for the next agent session — do not delete them."]
    (out / f"self_test-{stamp}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "LATEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{payload['passed']}/{payload['total']} passed — report in {out}/self_test-{stamp}.md")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

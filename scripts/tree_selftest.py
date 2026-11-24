#!/usr/bin/env python3
"""Recreate the owner's five hand-drawn tree pictures using only tree.py, no LLM.

Run:  python3 scripts/tree_selftest.py [--out flows/tree-dev/selftest]
Writes one PNG per picture and prints what each one shows, plus the refusal tests
(duplicate function, dotted without condition, depth cap, two concurrent writers).
"""
import argparse, json, os, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable


def tree(d, *args, check=True, inp=None):
    r = subprocess.run([PY, "-I", str(HERE / "tree.py"), "--dir", str(d), *args],
                       capture_output=True, text=True, input=inp)
    if check and r.returncode != 0:
        raise SystemExit(f"tree.py {' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
    return r


def block(d, **b):
    return tree(d, "add-block", "--json", "-", inp=json.dumps(b))


def box(i, title, story, desc):
    return {"id": i, "title": title, "desc": desc, "story": story}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE.parent / "flows" / "tree-dev" / "selftest"))
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists():
        subprocess.run(["rm", "-rf", str(out)])
    d1 = out / "p1-tower"
    d5 = out / "p5-dotted"

    # ---------- picture 1: the main tree t1, with one unexplained input ----------
    tree(d1, "init", "--section", "Owner example (t1 tree)", "--depth-cap", "6")
    s0 = "Hi, how are you, 1.2 s at 48 kHz = 57,600 samples"
    block(d1, **box("t1_s0", "t1, s0", s0, "Audio in: the microphone is open"))
    block(d1, **box("t1_s1", "t1, s1", "57,600 -> 16 kHz -> 19,200 samples", "Convert and chunk"))
    block(d1, **box("t1_s2_1", "t1, s2.1", "chunk 1 of 37 -> 0.86", "Voice detector (speech)"))
    block(d1, **box("t1_s2_2", "t1, s2.2", "1.2 s -> 2 clocks", "Timers"))
    block(d1, **box("t1_s3", "t1, s3", "0.86 >= 0.50 -> True", "Speech started"))
    block(d1, **box("t1_s4", "t1, s4", "1.2 s -> utterance, 19,200 samples", "Utterance ready"))
    for f, t, lab in [("t1_s0", "t1_s1", "audio"), ("t1_s1", "t1_s2_1", "window"),
                      ("t1_s1", "t1_s2_2", "window"), ("t1_s2_1", "t1_s3", "probability"),
                      ("t1_s2_2", "t1_s3", "clock"), ("t1_s3", "t1_s4", "started")]:
        tree(d1, "add-edge", f, t, "--label", lab)
    tree(d1, "open-end", "--box", "t1_s2_1", "--kind", "in",
         "--note", "some input we have no way to understand from t1")
    print(tree(d1, "build").stdout.strip())

    # ---------- picture 2: t2,s(n) arrives above t1,s2.1 ----------
    block(d1, id="t2_sn", title="t2, s(n)", desc="the function that produces it",
          side="above", anchor="t1_s2_1", branch="t2", step=1,
          story="the missing input, now named")
    tree(d1, "add-edge", "t2_sn", "t1_s2_1", "--label", "the input")
    tree(d1, "close-end", "e1", "--link", "t2_sn")
    r = tree(d1, "build", "--look", "t1_s2_1")
    print(r.stdout.strip())

    # ---------- picture 3: two producers above t2,s(n) ----------
    block(d1, id="t2_sn1_1", title="t2, s(n-1).1", desc="first producer",
          side="above", anchor="t2_sn", branch="t2", step=2, story="1.2 s -> 37 windows")
    block(d1, id="t2_sn1_2", title="t2, s(n-1).2", desc="second producer",
          side="above", anchor="t2_sn", branch="t2", step=2, story="windows -> scores")
    tree(d1, "add-edge", "t2_sn1_1", "t2_sn", "--label", "input 1")
    tree(d1, "add-edge", "t2_sn1_2", "t2_sn", "--label", "input 2")
    r = tree(d1, "build", "--look", "t2_sn")
    print(r.stdout.strip())

    # ---------- picture 4: t3,s1 is one box feeding two trees ----------
    block(d1, id="t3_s1", title="t3, s1", desc="shared producer", branch="t3", step=1,
          functions=["t3.py:s1"], story="scores -> 0.86")
    tree(d1, "add-edge", "t3_s1", "t2_sn1_2", "--label", "scores")
    tree(d1, "add-edge", "t3_s1", "t1_s4", "--label", "ready")
    r = tree(d1, "build", "--look", "t3_s1")
    print(r.stdout.strip())
    # the same function reached again must be refused, not drawn twice
    r = tree(d1, "add-block", "--json", "-", check=False,
             inp=json.dumps({"title": "t3, s1 again", "functions": ["t3.py:s1"]}))
    print("picture 4 refusal:", r.returncode, r.stderr.strip().splitlines()[0] if r.stderr else "")
    tree(d1, "build", "--tiles")

    # ---------- picture 5: one-of-two dotted arrows with conditions ----------
    tree(d5, "init", "--section", "Owner example (dotted split)")
    block(d5, **box("s1", "t1, s1", "1.2 s -> 37 windows", "Chunked audio"))
    block(d5, **box("s2_1", "t1, s2.1", "chunk 1 -> 0.86", "Voice detector"))
    block(d5, **box("s2_2", "t1, s2.2", "1.2 s -> 2 clocks", "Timers"))
    block(d5, **box("s3", "t1, s3", "0.86 >= 0.50 -> True", "Speech started"))
    tree(d5, "add-edge", "s1", "s2_1", "--style", "dotted", "--condition", "t < 30 s")
    tree(d5, "add-edge", "s1", "s2_2", "--style", "dotted", "--condition", "t > 30 s")
    tree(d5, "add-edge", "s2_1", "s3", "--label", "probability")
    tree(d5, "add-edge", "s2_2", "s3", "--label", "clock")
    print(tree(d5, "build", "--look", "s1").stdout.strip())
    r = tree(d5, "add-edge", "s1", "s3", "--style", "dotted", check=False)
    print("dotted-without-condition refusal:", r.returncode,
          r.stderr.strip().splitlines()[0] if r.stderr else "")

    # ---------- depth cap ----------
    r = tree(d5, "add-block", "--json", "-", check=False,
             inp=json.dumps({"title": "too deep", "branch": "x", "step": 99}))
    print("depth-cap refusal:", r.returncode, r.stderr.strip().splitlines()[0] if r.stderr else "")

    # ---------- two writers at once ----------
    procs = [subprocess.Popen([PY, "-I", str(HERE / "tree.py"), "--dir", str(d5), "add-block",
                               "--json", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) for _ in range(2)]
    for i, p in enumerate(procs):
        p.communicate(json.dumps({"title": f"parallel {i}", "functions": [f"p.py:{i}"]}))
    print("concurrent writers:", [p.returncode for p in procs])
    print(tree(d5, "status").stdout)
    print(f"\nPNGs are in {d1}/look, {d1}/tree_overview.png and {d5}/look")


if __name__ == "__main__":
    main()

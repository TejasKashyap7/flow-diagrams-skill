#!/usr/bin/env python3
"""tree_driver.py — run the tree workflow: one main agent, parallel branch agents.

The state lives in tree.py (file-locked). The driver does not draw anything itself: it starts
agents, hands out open ends, stops them on timeouts, and writes a report.

  python3 scripts/tree_driver.py --dir flows/sr-tree --section "Speech Recognition (iPad)" \
      --code flows/code-snapshot-assistant02 \
      --brief "step 0 is the microphone tap in ConversationalAgentMicrophone; the section ends \
               when the transcript is handed to the response side (receiveUtterance)" \
      [--max-parallel 3] [--depth-cap 6] [--model claude-opus-5-thinking-high] \
      [--agent-cmd 'agent -p --force --trust --model {model} --workspace {skill} --add-dir {code}'] \
      [--agent-timeout-min 60] [--total-timeout-min 240]

`--agent-cmd` is a template, so any headless CLI works (e.g. 'claude -p --model sonnet'). It
gets {model} {skill} {code} substituted and the prompt on stdin.
"""
from __future__ import annotations

import argparse, json, os, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
VOCAB = str(Path.home() / ".claude" / "VOCABULARY.md")


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Log:
    def __init__(self, p: Path):
        self.p = p

    def __call__(self, msg):
        line = f"[{now()}] {msg}"
        print(line, flush=True)
        with open(self.p, "a") as f:
            f.write(line + "\n")


class Agent:
    def __init__(self, name, role, prompt, tpl, model, d, code, log, timeout):
        self.name, self.role, self.t0 = name, role, time.time()
        self.timeout, self.log = timeout, log
        cmd = tpl.format(model=model, skill=SKILL, code=code).split()
        self.p = subprocess.Popen(cmd, cwd=str(SKILL), stdin=subprocess.PIPE,
                                  stdout=open(d / f"agent-{name}.log", "w"),
                                  stderr=subprocess.STDOUT, text=True)
        self.p.stdin.write(prompt)
        self.p.stdin.close()
        log(f"started {role} agent {name} (pid {self.p.pid})")

    def alive(self):
        if self.p.poll() is None and time.time() - self.t0 > self.timeout * 60:
            self.log(f"{self.name}: timeout after {self.timeout} min, stopping")
            self.p.terminate()
        return self.p.poll() is None

    def minutes(self):
        return round((time.time() - self.t0) / 60, 1)


def tree(d, *args, check=True):
    r = subprocess.run([sys.executable, "-I", str(HERE / "tree.py"), "--dir", str(d), *args],
                       capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SystemExit(f"tree.py {' '.join(args)} failed: {r.stdout}\n{r.stderr}")
    return r


def prompt(tpl_path, **kw):
    s = Path(tpl_path).read_text()
    for k, v in kw.items():
        s = s.replace("{" + k + "}", str(v))
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--section", required=True)
    ap.add_argument("--code", required=True)
    ap.add_argument("--brief", required=True, help="where step 0 is and where this section ends")
    ap.add_argument("--max-parallel", type=int, default=3)
    ap.add_argument("--depth-cap", type=int, default=6)
    ap.add_argument("--model", default="claude-opus-5-thinking-high")
    ap.add_argument("--agent-cmd", default="agent -p --force --trust --model {model} "
                                           "--workspace {skill} --add-dir {code}")
    ap.add_argument("--agent-timeout-min", type=int, default=60)
    ap.add_argument("--total-timeout-min", type=int, default=240)
    ap.add_argument("--story-name", default="Tejas:")
    a = ap.parse_args()

    d = Path(a.dir).resolve()
    d.mkdir(parents=True, exist_ok=True)
    log = Log(d / "driver.log")
    t0 = time.time()
    log(f"tree run: section '{a.section}', code {a.code}, max parallel {a.max_parallel}")

    if not (d / "tree.state.json").is_file():
        tree(d, "init", "--section", a.section, "--depth-cap", str(a.depth_cap),
             "--story-name", a.story_name)

    st = prompt(HERE / "tree_prompts" / "main.md", DIR=d, CODE=a.code, SECTION=a.section,
                BRIEF=a.brief, VOCAB=VOCAB, DEPTH_CAP=a.depth_cap, STORY_NAME=a.story_name,
                MAX_PARALLEL=a.max_parallel)
    agents = [Agent("main", "main", st, a.agent_cmd, a.model, d, a.code, log,
                    a.agent_timeout_min)]
    finished, spawned = [], 0

    while True:
        for x in list(agents):
            if not x.alive():
                log(f"agent {x.name} finished after {x.minutes()} min")
                finished.append(x)
                agents.remove(x)
        ends = json.loads(tree(d, "ends", "--json").stdout or "[]")
        open_ends = [e for e in ends if e["state"] == "open"]
        live_branches = [x for x in agents if x.role == "branch"]
        for e in open_ends:
            if len(live_branches) >= a.max_parallel:
                break
            name = f"b{spawned + 1}"
            r = tree(d, "claim", e["id"], "--agent", name, check=False)
            if r.returncode != 0:
                continue
            spawned += 1
            log(f"open end {e['id']} at {e['box']} handed to {name}: {e['note']}")
            bp = prompt(HERE / "tree_prompts" / "branch.md", DIR=d, CODE=a.code, SECTION=a.section,
                        VOCAB=VOCAB, DEPTH_CAP=a.depth_cap, STORY_NAME=a.story_name,
                        END=e["id"], BOX=e["box"], KIND=e["kind"], NOTE=e["note"],
                        HINT=e.get("hint") or "(none recorded)", AGENT=name,
                        MAIN_BOXES=len(json.loads(tree(d, "status", "--json").stdout)["boxes"]))
            agents.append(Agent(name, "branch", bp, a.agent_cmd, a.model, d, a.code, log,
                                a.agent_timeout_min))
            live_branches = [x for x in agents if x.role == "branch"]

        if not agents:
            ends = json.loads(tree(d, "ends", "--json").stdout or "[]")
            if not any(e["state"] != "closed" for e in ends):
                log("no agents left and no open ends: done")
                break
            if (time.time() - t0) / 60 > a.total_timeout_min:
                log("total timeout reached with open ends left; stopping")
                break
        if (time.time() - t0) / 60 > a.total_timeout_min:
            log("total timeout reached; stopping live agents")
            for x in agents:
                x.p.terminate()
            break
        time.sleep(20)

    r = tree(d, "build", "--tiles", check=False)
    log(r.stdout.strip().splitlines()[0] if r.stdout.strip() else "final build failed")
    st = json.loads(tree(d, "status", "--json").stdout)
    lines = [f"# Tree run report — {a.section}", f"generated {now()}", "",
             f"- boxes {st['boxes']}, edges {st['edges']}, open {st['open']}, claimed {st['claimed']}",
             f"- wall clock {(time.time() - t0) / 60:.0f} min, {len(finished)} agents finished",
             "", "## Agents"]
    lines += [f"- {x.name} ({x.role}) {x.minutes()} min, exit {x.p.poll()}" for x in finished]
    lines += ["", "## Open ends"]
    for e in st["ends"].values():
        lines.append(f"- {e['id']} [{e['kind']}] at {e['box']}: {e['note']} -> {e['state']}"
                     + (f" ({e['closed']})" if e.get("closed") else ""))
    (d / "DRIVER-REPORT.md").write_text("\n".join(lines) + "\n")
    log(f"report: {d / 'DRIVER-REPORT.md'}")


if __name__ == "__main__":
    main()

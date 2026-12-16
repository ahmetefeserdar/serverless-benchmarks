# E13: two harness patterns on 710.web-fetch, ReAct loop vs plan-and-execute (2026-12-16)

**Status:** planned. Hypotheses committed before any run.

## Question
Copik (midterm): same model, different harnesses = another source of heterogeneity. Ahmet covered
this for `720.code-exec` (minimal loop, Claude Code with our tools, Claude Code with its own tools).
For `710.web-fetch` every trace so far comes from one harness, the minimal ReAct-style loop of
`agentic/record.py`. E13 adds a second agent pattern and records both side by side with the same
model, before `muse-spark-1.3-contributor` is retired (2026-12-16 17:00 CET):

- **react** (existing, `agent: minimal-loop`): tools offered every turn; the model fetches, reads,
  fetches again, and answers when it wants (parallel calls in one reply run in parallel).
- **plan-execute** (new, `--harness plan-execute`): the system prompt asks for every page in the first
  reply; the harness runs that one round in parallel, then switches the tools off, so the second turn
  must be the answer. The pattern of plan-and-execute agents (e.g. LangGraph's plan-and-execute
  template), not an external framework: both harnesses are our own code.

Plan-and-execute batches the tool calls of a session into one round (Copik's batching factor), so it
changes the number of model turns, the model time a one-call function idles through, and the number of
invocations per-step pays for.

## Setup
- Recorder: `agentic/record.py [--harness plan-execute]`, `710.web-fetch` size `test`, SeBS local,
  live Wikipedia fetches frozen as snapshots (as E1/E1b). Laptop on battery (recording only; see E10).
- Tasks: E1b's two tasks, unchanged:
  - `faas`: "What is function as a service, and which cloud providers offer it? Use Wikipedia."
  - `history`: "Summarise the history of cloud computing in three sentences. Use Wikipedia."
- Per task 5 pairs, each pair one react and one plan-execute session back to back, the order
  alternating per pair, so both harnesses see the same API load (Spark's last day; E10 saw slower
  turns than on 12-08). Traces: `agentic/traces/harness-{react,plan}-{faas,history}-rNN.json`.
- Baseline from E1b (react, 2026-12-15): faas 5–9 turns, 8–20 fetches, 28–55 s model time, 5.6 s
  median per turn; history 2–4 turns, 1–3 fetches, 12–20 s, 2.7 s per turn.

## Hypotheses (written before running)
- **H1 (protocol).** Every plan-execute session has exactly 2 model turns, at least 1 fetch, and ends
  with an answer.
- **H2 (fetches).** faas: plan-execute 2–6 fetches per session vs react 8–20; history: both 1–3.
- **H3 (model time per session).** faas: plan-execute at least 30% below react; history: within ±30%
  (react already needs only 2–4 turns there).
- **H4 (per turn).** plan-execute's median per turn is 1.2–2× react's (its answer turn reads every page
  at once).

*Rule:* if H3 holds for faas, the talk and report list the harness pattern (with the model, E12) as a
factor that changes the model time per session and the invocations per session; if not, the harness is
reported as changing the trajectory shape but not the cost on this tool.

## Results
(pending)

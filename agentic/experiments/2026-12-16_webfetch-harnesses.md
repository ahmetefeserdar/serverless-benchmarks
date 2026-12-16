# E13: two harness patterns on 710.web-fetch, ReAct loop vs plan-and-execute (2026-12-16)

**Status:** recorded 2026-12-16 16:22–16:30 (20 sessions, all completed). Hypotheses committed
before any run (c1f205c5). Replays: see E11.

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
Per session (model time = sum of the model's latencies; fetches = web-fetch calls):

| task | harness | turns | fetches | model time | median per turn | input tokens |
|---|---|---|---|---|---|---|
| faas | react r01–r05 | 7, 9, 7, 5, 5 | 13, 16, 9, 7, 6 | 43.6, 54.9, 41.2, 21.8, 22.1 s | 5.13 s | 24k–91k |
| faas | plan-execute r01–r05 | 2 ×5 | 2 ×5 | 15.1, 16.3, 28.4, 20.6, 14.5 s | 8.36 s | 3.4k–4.5k |
| history | react r01–r05 | 4 ×5 | 3 ×5 | 16.3, 22.9, 19.4, 15.6, 17.2 s | 3.33 s | 12.9k |
| history | plan-execute r01–r05 | 2 ×5 | 2, 2, 2, 1, 1 | 20.4, 12.9, 11.6, 12.4, 13.7 s | 6.78 s | 3.5k–6.4k |

Medians of the model time per session: faas react 41.2 s vs plan-execute 16.3 s (−60%); history
17.2 s vs 12.9 s (−25%). First turn (the plan) vs react's first turn: faas 9.04 s vs 2.27 s, history
5.66 s vs 2.68 s. Tokens: 352k in, 39k out for all 20 sessions.

## Verdict
- **H1 right.** 10 of 10 plan-execute sessions: 2 turns, 1–2 fetches, an answer at the end.
- **H2 mostly right.** faas: plan-execute 2 fetches (in 2–6); react 6–16 (predicted 8–20; two runs at
  6–7). history: both in 1–3. Planning up front, the model asks for only 2 pages and never reads
  further into one; react on faas opens 6–10 distinct pages and reads on into some with `start_index`
  (0–3 times per session), hence its 6–16 fetches.
- **H3 right.** faas −60% (rule: at least 30%); history −25% (within ±30%).
- **H4 half right.** Per turn plan-execute / react: faas 1.63× (in 1.2–2×), history 2.04× (just above).
  The plan itself is a slow turn (faas 9.0 s vs 2.3 s), but it replaces 3–7 short turns.
- **Rule:** H3 holds for faas, so the talk/report list the harness pattern beside the model (E12) as a
  factor: on a multi-page task it cut the model time per session by 60% and the invocations per
  session from 6–16 to 2.
- Not measured: answer quality. plan-execute answers from 2 page beginnings (3.4–6.4k input tokens),
  react from up to 16 page parts (12.9–91k), so the cheaper harness may give a thinner answer.

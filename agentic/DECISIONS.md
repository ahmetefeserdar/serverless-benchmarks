# Design decisions

One entry per decision: what we chose, what else was on the table, and why. Newest last.
Entries are written when the decision is made, so the report's design section can be
assembled from this file. A decision that is later reversed stays here, with a pointer to
the entry that replaces it.

| id | date | decision | status |
|---|---|---|---|
| D1 | 2026-11-11 | Agentic benchmarks live in category `700.agentic` | active |
| D2 | 2026-11-11 | Own trace format (v0.1), LLM turns stored as latency only | active, see D9 |
| D3 | 2026-11-11 | Pages are pinned Wikipedia snapshots, not live fetches | active, see D10 |
| D4 | 2026-11-11 | Parallel tool calls are a `group` of steps | active |
| D5 | 2026-11-18 | Session state: `session` field, one-call vs per-step replay | active |
| D6 | 2026-11-18 | Prototype traces with a local model (Ollama, qwen2.5:3b) | superseded by D7 |
| D7 | 2026-12-02 | Record traces with Muse Spark 1.3 Contributor | active |
| D8 | 2026-12-02 | API keys never enter the repository or the traces | active |
| D9 | 2026-12-02 | Keep v0.1 internally, export to ATIF | planned |
| D10 | 2026-12-02 | Serve pages from our own web server with injected latency | active (E2) |
| D11 | 2026-12-04 | Local experiments: plugged in, modes interleaved, machine state logged | active |

---

### D1: category `700.agentic` (2026-11-11)
- **Choice:** the four benchmarks are `710.web-fetch`, `720.code-exec`, `730.browser`, `740.pipeline` under `benchmarks/700.agentic/`.
- **Why:** SeBS groups benchmarks by numbered category; `600` is taken by workflows.

### D2: own trace format v0.1 (2026-11-11)
- **Choice:** one JSON file per agent run with ordered `llm` and `tool` steps (`TRACE_FORMAT.md`). An `llm` step stores only `latency_s` and token counts, not the model's text.
- **Alternatives:** store full chat transcripts (OpenAI message format); adopt an existing trajectory format.
- **Why:** replay needs only how long the model took and which tools it called. Without message content the traces stay small and the replayer stays simple. At the midterm (2026-11-19) Copik asked us to check existing formats first and justify our own otherwise; see D9.

### D3: pinned page snapshots (2026-11-11)
- **Choice:** `record.py` fetches pages live while recording, then `snapshot.py` stores each page in `benchmarks-data` pinned by Wikipedia `oldid` (with sha256), and the trace refers to the stored page.
- **Alternatives:** fetch live Wikipedia during replay.
- **Why:** live fetches made one replay take 25 s against 2.00 s ± 0.03 s from snapshots (`traces/mock-compare-001.json`), and pages change over time. Benchmarks must be reproducible.
- **Open:** snapshots are not committed; Copik suggested `serverless-benchmarks-data` (100 MB per-file limit) or a stable URL.

### D4: parallel tool calls as `group` (2026-11-11)
- **Choice:** consecutive tool steps with the same `group` value run in parallel.
- **Why:** models often issue several tool calls in one turn (seen in our Ollama and Muse traces); on a cloud platform each parallel call can start its own container, which is exactly the cold-start behaviour we want to measure.

### D5: session state and replay modes (2026-11-18, proposed by Ahmet)
- **Choice:** tool steps with the same `session` share state. The replayer runs a session either in **one call** (one invocation that also waits through the LLM turns) or **per step** (one invocation per tool call, state saved to and loaded from storage).
- **Why:** this is the main trade-off we study: an idle function waiting for the model costs money, while splitting into many invocations costs state transfer and cold starts. First numbers (`code-exec`, 3 runs each): billed 5.06 s one call vs 3.91 s per step.
- Related fields: `inputs_from` (pipelines, proposed by Elif), `expect` (output validation, proposed by Ahmet).

### D6: prototype traces with a local model (2026-11-18), superseded by D7
- **Choice:** Ollama in Docker with `qwen2.5:3b`, any OpenAI-compatible endpoint via `LLM_BASE_URL` / `LLM_MODEL`.
- **Why:** no API access yet. **Problem:** on a laptop CPU the model was >96% of every trace, so its latencies are not realistic.

### D7: Muse Spark 1.3 Contributor for recording (2026-12-02)
- **Choice:** model `muse-spark-1.3-contributor` on the Meta Model API (`https://api.meta.ai/v1`, OpenAI-compatible), with the shared key from Copik.
- **Alternatives:** `muse-spark-1.3` standard ($1.25 / $4.25 per 1M input/output tokens); a newer model Copik mentioned.
- **Why:** recommended by Copik; $0.10 / $0.20 per 1M tokens, about 12× / 21× cheaper than standard. "Contributor" means Meta may train on the traffic, which is fine because our tasks are public. Rate limit 150 requests/min is enough. 20 recordings cost about $0.045 (`experiments/2026-12-02_muse-latency.md`).
- **Later:** other models or harnesses add variation between trajectories (Copik's suggestion).

### D8: no keys in the repository (2026-12-02)
- **Choice:** the key lives in a private file outside the repository and is passed to `record.py` only as an environment variable. Traces store model name, latency and token counts, never request headers; raw transcripts (`traces/*.transcript.json`) are git-ignored.
- **Check (2026-12-04):** every committed Muse trace contains only the fields of `TRACE_FORMAT.md`, and all their string values are page names, numbers, the model name and the date. No credential can be in them.

### D9: ATIF export (2026-12-02, planned)
- **Choice:** keep v0.1 as the replayer's input and add a converter to ATIF (Agent Trajectory Interchange Format, Harbor RFC 0001, v1.7).
- **Alternatives:** OpenTelemetry GenAI spans (good timing, heavier, OTLP); SWE-agent trajectories (no formal spec).
- **Why:** ATIF already has several tool calls per model output (our `group`) and token metrics; our extra fields (`latency_s`, `session`, `inputs_from`, `expect`) fit its `extra` objects. Converting keeps the replayer simple and makes our traces readable by existing tools.

### D10: pseudo-internet (2026-12-02, planned)
- **Choice:** a small web server serves the pinned pages and waits a configurable delay before answering (profiles such as same data centre, cross data centre, cross continent). `web-fetch` and the browser fetch from it over the network.
- **Alternatives:** read snapshots from object storage (current); Mahimahi-style record-and-replay of full HTTP traffic.
- **Why:** the benchmarks are about fetching external resources, so the network cost must be part of the measurement and must be controllable. Suggested by Copik at the midterm; precedent: Mahimahi (USENIX ATC 2015), self-hosted sites in WebArena.
- **Design (2026-12-04):** Python standard-library threaded server, pages at `/wiki/<Title>`; delay is injected before the response (latency only, no bandwidth limit); fixed or sampled from a measured distribution with a seed; every request logged. Locally bound to the Docker bridge address only. `web-fetch` takes an optional `base_url` and falls back to object storage without it. On a cloud platform the same server runs on a small VM. First check: `experiments/2026-12-04_pseudonet.md` (E2).

### D11: how local experiments are run (2026-12-04)
- **Choice:** local measurements run with the laptop plugged in; when two modes are compared, they alternate per repetition; power supply state, CPU energy preference, load and CPU frequency are logged before every replay.
- **Why:** E3's first run on battery slowed down by ~1.8× partway through (CPU energy preference `balance_power`; a CPU micro-test took 1.16 s on battery vs 0.69–0.83 s plugged in). Alternating the modes makes any remaining drift hit both equally. Details: `experiments/2026-12-04_session-vs-per-step.md`.

# E2: pseudo-internet, how much does network delay matter for web-fetch? (2026-12-04)

**Status:** done (2026-12-04). Hypotheses and decision rules were committed before any run (2abb6ac8).

## Question
1. Does the pseudo-internet server (D10) add exactly the delay we configure, and nothing else?
2. With realistic LLM waits (E1), how much does network delay change an agent run that uses `web-fetch`?
3. What delay does a real fetch from Wikipedia have, measured from our machine (Copik: "fetch a real resource ~100× and use the distribution")?

## What gets built
| piece | what it does |
|---|---|
| `agentic/pseudonet.py` | small HTTP server (Python standard library, threaded). Serves the pinned pages at `/wiki/<Title>` and waits a delay before answering: fixed (`--delay-ms N`) or sampled from a file of measured delays (`--delay-file`, seeded). Logs every request (time, page, delay, bytes) to CSV. Bound to the Docker bridge address only (`172.17.0.1`), so it is not reachable from outside the laptop. |
| `710.web-fetch` | new optional input `base_url`: if set, the page is fetched over HTTP from `<base_url>/wiki/<page>`; otherwise unchanged (object storage). Existing traces and runs keep working. |
| `agentic/replay.py` | new option `--pseudonet URL`: adds `base_url` to every `web-fetch` call. |
| `agentic/measure_latency.py` | fetches one URL N times and stores the time to first byte of each request. |

## Setup
- Code: `agentic/integration` after the commit that adds the pieces above; laptop, Docker, SeBS local backend, `710.web-fetch` size `test`.
- Delays `d` ∈ {0, 10, 50, 100, 200} ms (fixed), plus the measured Wikipedia distribution (E2c). The values are a sweep, not claims about specific data-centre distances; named profiles come later with cited numbers.
- Baseline from E1 (pages from object storage): `fetch_time` 3–17 ms, parsing (`compute_time`) 156–484 ms, per page.

**E2a, the server itself.** Invoke `web-fetch` on `Serverless_computing` 21× per `d` in one warm container, drop the first call. Record `fetch_time` and `compute_time`.

**E2b, agent runs (trimmed).** Replay 5 Muse traces from E1 (`muse-webfetch-001`, `-r02` … `-r05`; 3–6 tool calls each) once at `d = 0` and once at `d = 200` ms, with recorded LLM waits (`--latency-scale 1`). About 4 min in total. Compare end-to-end time and tool share. The full sweep (20 traces × 4 delays, ~80 min) was cut on 2026-12-04: its outcome is mostly predictable from E1 by arithmetic, and the final talk is 10 days away.

**E2c, real delay.** `measure_latency.py` on `https://en.wikipedia.org/wiki/Serverless_computing`, 100 requests, 1 s apart.

## Hypotheses (written before running)
**H1 (server is exact).** `fetch_time ≈ d + c` with slope 0.95–1.05 and `c` ≤ 20 ms (about the storage fetch it replaces). `compute_time` does not change with `d` (within ±10%).
*Rule:* if the slope is outside 0.95–1.05 or `c` > 50 ms, fix the server before E2b.

**H2 (network is second-order next to the LLM).** Predicted from the shapes of the 5 traces (recorded LLM waits, E1 per-page function times, and each call adds `d` because local SeBS serves calls one after another):

| d | 0 | 200 ms |
|---|---|---|
| tool share of end-to-end time, median (range) | ~10.6% (7–12%) | ~14.7% (10–17%) |
| end-to-end growth vs d = 0, median (range) | 0 | ~4.8% (3.6–6.6%) |

Over all 20 traces the same arithmetic gives ~13% at 200 ms; these 5 have more tool calls than average. **The prediction sits right at the 15% threshold below**, so the rule's outcome is genuinely open.

*Rule:* if the median tool share at 200 ms stays **below 15%**, network delay is a secondary factor for `web-fetch`; E3 keeps one network setting and spends its runs on invocation mode and cold starts. If it is 15% or more, network delay becomes an E3 axis.

**H3 (real Wikipedia).** Median time to first byte from the laptop 30–150 ms, 95th percentile below 300 ms.
*Rule:* the measured distribution becomes the "real internet" profile for later runs. If the median is above 200 ms, extend the E2a/E2b sweep to 500 ms.

## Known limitations (before running)
- Only latency is injected, not bandwidth: a 527 KB page arrives instantly after the delay. A real link adds transfer time (e.g. ~42 ms at 100 Mbit/s).
- Locally one container serves parallel calls one after another; on a cloud platform a parallel pair would start two containers and pay `d` once.
- `compute_time` (HTML parsing) is laptop CPU time; cloud CPUs differ.

## Results
Ran 2026-12-04, 13:18–13:35, laptop, SeBS local backend, `710.web-fetch` size `test` (one container).
Scripts: `2026-12-04_pseudonet_e2a.py`, `2026-12-04_pseudonet_e2b.py`. Raw outputs and the server's
request logs: `data/2026-12-04_pseudonet/`.

**E2a, the server itself** (`Serverless_computing`, 20 warm calls per delay, first call dropped):

| injected d | 0 | 10 ms | 50 ms | 100 ms | 200 ms |
|---|---|---|---|---|---|
| `fetch_time`, median | 4.4 ms | 14.7 ms | 54.7 ms | 105.1 ms | 205.0 ms |
| `compute_time`, median | 177.8 ms | 184.5 ms | 182.5 ms | 182.4 ms | 187.6 ms |

Linear fit over all 100 kept calls: `fetch_time = 1.003 × d + 4.6 ms`. Through the server the
function gets the same 184,757 bytes and produces the same Markdown as from object storage.

**E2b, agent runs** (5 Muse traces, recorded LLM waits):

| trace | tool calls | total d=0 | total d=200 | tool share d=0 | tool share d=200 |
|---|---|---|---|---|---|
| `muse-webfetch-001` | 3 | 16.57 s | 17.10 s | 7.6% | 10.4% |
| `-r02` | 4 | 19.90 s | 20.62 s | 7.4% | 10.6% |
| `-r03` | 6 | 25.01 s | 26.20 s | 10.7% | 14.7% |
| `-r04` | 4 | 12.04 s | 12.87 s | 11.0% | 16.7% |
| `-r05` | 5 | 16.78 s | 17.84 s | 10.4% | 15.7% |
| **median** | | | | **10.4%** | **14.7%** |

End-to-end growth from 0 to 200 ms: median **4.7%** (3.2–6.9%).

**E2c, real Wikipedia** (`https://en.wikipedia.org/wiki/Serverless_computing`, 100 requests 1 s apart,
from the laptop, 13:19 local time; every request opens a new connection, so the time includes DNS,
TCP and TLS setup):

| time to first byte | min | median | 95th percentile | max |
|---|---|---|---|---|
| | 47.6 ms | 133.8 ms | 263.0 ms | 2125.1 ms |

Full download median 183.3 ms. The live page was 181.7–182.1 KB, while our snapshot (oldid
1375122930, pinned 2026-11-11) is 184.8 KB: the article changed in the meantime.

## Verdict
- **H1 right.** Slope 1.003 (rule: 0.95–1.05), offset 4.6 ms (rule: ≤ 20 ms), parsing time unchanged
  within +6% (rule: ±10%). The server adds exactly the configured delay, so it can be used for later runs.
- **H2 right on the numbers, borderline on the rule.** Predicted 14.7% tool share and 4.8% growth at
  200 ms; measured 14.7% and 4.7%. The arithmetic from E1 (each call adds `d`, LLM waits fixed) explains
  the runs fully. The median is just below the 15% threshold, so by the rule network delay is a secondary
  factor and E3 keeps one network setting. But 3 of the 5 runs are above 15%: for tool-heavy runs the
  network is not negligible. Two things push the share down in practice: the measured real delay (E2c
  median 134 ms) is below 200 ms, and on a cloud platform parallel calls pay the delay once, not once
  per call.
- **H3 right.** Median 133.8 ms (predicted 30–150 ms), 95th percentile 263 ms (predicted < 300 ms). Near
  the top of the range: the predicted range assumed a closer Wikipedia data centre or connection reuse.
  One request took 2.1 s, so the distribution has a long tail.
- **Side result for D3:** the live article differs from the pinned snapshot after three weeks, which
  confirms that replays must not fetch live pages.

## Next
- E3 uses one network setting: the measured Wikipedia distribution (`--delay-file
  data/2026-12-04_pseudonet/wikipedia-latency.json`), which is realistic and costs nothing extra.
- E3 spends its runs on Copik's core question: one invocation per tool call vs one session, cold starts,
  idle waiting for the model.
- On GCP, `pseudonet.py` runs on a small VM; compare its measured delay with E2c.
- Not done: bandwidth limits, named data-centre profiles with cited numbers (only if a reviewer asks).

# E2: pseudo-internet, how much does network delay matter for web-fetch? (2026-12-04)

**Status:** planned. Hypotheses and decision rules below were written before any run.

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
*(to be filled after the runs)*

## Verdict
*(H1 / H2 / H3: right or wrong, and why)*

## Next
*(to be filled)*

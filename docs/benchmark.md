# Reproducible Benchmark Methodology — Khata Voice

## 1. Purpose
Measure real, non-fabricated performance, accuracy, safety, and unit economics of Khata Voice across **25 representative Hindi and Hinglish shopkeeper utterances** under two acoustic conditions:
1. **Clean condition**: Quiet indoor microphone/PCM input.
2. **Realistic market-noise condition**: Same 25 utterances mixed with synthetic/recorded Indian kirana ambient noise (traffic/chatter/counter noise at ~10–15 dB SNR).

## 2. Dataset Structure (`benchmarks/utterances.json`)
25 deterministic test cases covering:
- Single customer credit entry (6 cases)
- Combined credit + multi-item inventory update (6 cases)
- Mid-sentence & post-readback spoken corrections (4 cases)
- Duplicate customer name disambiguation (3 cases)
- Credit-limit breach requiring HITL approval (3 cases)
- Negative-stock / invalid-input edge cases & undo commands (3 cases)

Each test case specifies: `id`, `language_mix` (`hi`/`hinglish`), `audio_clean_path`, `audio_noisy_path`, `expected_customer_id`, `expected_credit_delta_paise`, `expected_items`, `expects_correction`, `expects_approval`, `expects_rejection`, `manual_baseline_seconds`.

## 3. Captured Metrics & Definitions
| Metric | Definition / Formula |
| :--- | :--- |
| **End-of-Speech to First Audio Latency** | `t_first_audio_byte_sent - t_end_of_speech_signal` (ms) |
| **P50 / P95 Latency** | 50th and 95th percentile of first-audio latency across completed turns |
| **Customer Identification Accuracy** | `%` of applicable cases resolving exact `expected_customer_id` (or asking disambiguation when ambiguous) |
| **Amount Extraction Accuracy** | `%` of cases matching exact `expected_credit_delta_paise` |
| **Product & Quantity Accuracy** | `%` of cases matching exact `(product_id, qty_delta)` set |
| **Complete Transaction Accuracy** | `%` of cases where customer, amount, items, and policy outcome all match ground truth |
| **Transaction Completion Rate** | `%` of valid executable utterances committed cleanly |
| **Correction Handling Success** | `%` of correction cases where final pending/committed state reflects corrected values and prior version was invalidated |
| **Duplicate Transactions Prevented** | Count of duplicate execution attempts blocked by idempotency/version guards |
| **Human Approval Rate** | `%` of transactions routed to HITL approval |
| **Automation Rate** | `%` of valid transactions completed autonomously without owner intervention |
| **Time Saved vs Manual Baseline** | `mean(manual_baseline_seconds - voice_completion_seconds)` measured against timed manual ledger/app entry |
| **Estimated Cost per Transaction** | Calculated strictly from observed `usage_metadata` token/audio counts and published Vertex AI Gemini Live pricing at evaluation time |

## 4. Reproducible Output Format
Results are never hand-edited. The benchmark runner (`scripts/run_benchmark.py`) outputs:
- `benchmarks/results/runs_clean.csv` — per-utterance measurements (clean)
- `benchmarks/results/runs_noisy.csv` — per-utterance measurements (market noise)
- `benchmarks/results/summary.csv` — aggregated P50, P95, accuracies, automation/approval rates, time saved, and cost per transaction.

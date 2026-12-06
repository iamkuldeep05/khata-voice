"""Reproducible 25-utterance benchmark runner for Khata Voice (clean + market noise)."""

import argparse
import asyncio
import csv
import json
import math
import os
import sys
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
load_dotenv(ROOT / "backend" / ".env")

from app.agent.prompts import SYSTEM_INSTRUCTION  # noqa: E402
from app.agent.tools import TOOL_DECLARATIONS, ToolExecutor  # noqa: E402
from app.services.seed_service import seed_demo_store  # noqa: E402


# Minimal isolated in-memory Firestore matching backend/tests/test_slice3_4_transactions.py
class _Snap:
    def __init__(self, doc_id: str, data: dict | None) -> None:
        self.id = doc_id
        self._data = deepcopy(data)

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict | None:
        return deepcopy(self._data)


class _DocRef:
    def __init__(self, store: dict[str, dict], doc_id: str) -> None:
        self._store = store
        self._doc_id = doc_id

    def get(self, transaction=None) -> _Snap:
        if transaction is not None and getattr(transaction, "_ops", None):
            raise RuntimeError("Attempted read after write in a transaction.")
        return _Snap(self._doc_id, self._store.get(self._doc_id))

    def set(self, payload: dict) -> None:
        self._store[self._doc_id] = deepcopy(payload)

    def update(self, fields: dict) -> None:
        self._store[self._doc_id].update(deepcopy(fields))


class _Query:
    def __init__(self, store: dict[str, dict], filters: list[tuple[str, str, object]]) -> None:
        self._store = store
        self._filters = filters

    def where(self, *, filter) -> "_Query":
        return _Query(self._store, [*self._filters, (filter.field_path, filter.op_string, filter.value)])

    def stream(self):
        for doc_id, data in self._store.items():
            if all(op == "==" and data.get(field) == val for field, op, val in self._filters):
                yield _Snap(doc_id, data)


class _Coll:
    def __init__(self, store: dict[str, dict]) -> None:
        self._store = store

    def document(self, doc_id: str) -> _DocRef:
        return _DocRef(self._store, doc_id)

    def where(self, *, filter) -> _Query:
        return _Query(self._store, [(filter.field_path, filter.op_string, filter.value)])


class _Batch:
    def __init__(self) -> None:
        self._ops: list[tuple[_DocRef, dict]] = []

    def set(self, doc_ref: _DocRef, payload: dict) -> None:
        self._ops.append((doc_ref, payload))

    def commit(self) -> None:
        for doc_ref, payload in self._ops:
            doc_ref.set(payload)


class _Tx:
    def __init__(self) -> None:
        self._read_only = False
        self._max_attempts = 1
        self._id = b"bench-tx"
        self._ops: list[tuple[str, _DocRef, dict]] = []

    def _begin(self, retry_id=None) -> None:
        pass

    def _commit(self) -> list:
        for op, ref, payload in self._ops:
            if op == "set":
                ref.set(payload)
            else:
                ref.update(payload)
        return []

    def _rollback(self) -> None:
        self._ops.clear()

    def _clean_up(self) -> None:
        pass

    def set(self, doc_ref: _DocRef, payload: dict) -> None:
        self._ops.append(("set", doc_ref, deepcopy(payload)))

    def update(self, doc_ref: _DocRef, fields: dict) -> None:
        self._ops.append(("update", doc_ref, deepcopy(fields)))


class IsolatedBenchDb:
    def __init__(self) -> None:
        self._cols: dict[str, dict[str, dict]] = {}

    def collection(self, name: str) -> _Coll:
        return _Coll(self._cols.setdefault(name, {}))

    def batch(self) -> _Batch:
        return _Batch()

    def transaction(self) -> _Tx:
        return _Tx()


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 1)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo, hi = math.floor(rank), math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo), 1)


async def run_case(
    client: genai.Client,
    model: str,
    voice: str,
    case: dict[str, Any],
    pcm_path: Path,
    pricing: dict[str, float],
) -> dict[str, Any]:
    db = IsolatedBenchDb()
    seed_demo_store(db)  # type: ignore[arg-type]
    session_id = f"bench_{case['id']}"
    db.collection("sessions").document(session_id).set(
        {
            "session_id": session_id,
            "store_id": "store_sharma_kirana",
            "operator_user_id": "user_staff_1",
            "status": "ACTIVE",
            "active_pending_id": None,
            "last_committed_tx_id": None,
        }
    )
    executor = ToolExecutor(db, "store_sharma_kirana", session_id)  # type: ignore[arg-type]

    cfg = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        system_instruction=SYSTEM_INSTRUCTION,
        tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
            )
        ),
    )

    pcm_bytes = pcm_path.read_bytes()
    first_audio_ms: float | None = None
    last_pending: dict[str, Any] | None = None
    committed_tx: dict[str, Any] | None = None
    approval_req: dict[str, Any] | None = None
    search_statuses: list[str] = []
    rejected_errors: list[str] = []
    undone = False
    duplicates_prevented = 0

    usage_totals = {
        "prompt_tokens": 0,
        "response_tokens": 0,
        "thoughts_tokens": 0,
        "total_tokens": 0,
    }

    t_start = time.perf_counter()
    async with client.aio.live.connect(model=model, config=cfg) as session:
        t_eos: float | None = None

        async def _send_audio() -> None:
            nonlocal t_eos
            chunk_bytes = 1280  # 40ms at 16 kHz s16le
            for offset in range(0, len(pcm_bytes), chunk_bytes):
                chunk = pcm_bytes[offset : offset + chunk_bytes]
                await session.send_realtime_input(
                    audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                )
                await asyncio.sleep(0.02)
            # 600ms trailing silence for reliable VAD end-of-speech
            await session.send_realtime_input(
                audio=types.Blob(data=b"\x00" * 19200, mime_type="audio/pcm;rate=16000")
            )
            t_eos = time.perf_counter()
            await session.send_realtime_input(audio_stream_end=True)

        sent_confirm = False
        sent_undo = False

        async def _pump_until_done() -> None:
            nonlocal first_audio_ms, last_pending, committed_tx, approval_req, undone
            nonlocal sent_confirm, sent_undo, duplicates_prevented

            for _ in range(12):  # Max tool/model sub-turns per case
                async for msg in session.receive():
                    if msg.usage_metadata:
                        um = msg.usage_metadata
                        usage_totals["prompt_tokens"] = max(
                            usage_totals["prompt_tokens"], um.prompt_token_count or 0
                        )
                        usage_totals["response_tokens"] = max(
                            usage_totals["response_tokens"], um.response_token_count or 0
                        )
                        usage_totals["thoughts_tokens"] = max(
                            usage_totals["thoughts_tokens"], um.thoughts_token_count or 0
                        )
                        usage_totals["total_tokens"] = max(
                            usage_totals["total_tokens"], um.total_token_count or 0
                        )

                    if msg.data and first_audio_ms is None:
                        anchor = t_eos if t_eos is not None else t_start
                        first_audio_ms = round((time.perf_counter() - anchor) * 1000.0, 1)

                    if msg.tool_call and msg.tool_call.function_calls:
                        responses = []
                        for fc in msg.tool_call.function_calls:
                            res, _ = executor.execute(fc.name, dict(fc.args or {}))
                            if fc.name == "search_customer" and res.get("ok"):
                                search_statuses.append(res.get("status", ""))
                            elif fc.name == "check_inventory" and res.get("ok") and res.get("sufficient") is False:
                                rejected_errors.append("CHECK_INVENTORY_INSUFFICIENT")
                            elif fc.name == "prepare_transaction":
                                if res.get("ok"):
                                    last_pending = res
                                else:
                                    rejected_errors.append(res.get("error_code", "ERR"))
                            elif fc.name == "execute_transaction" and res.get("ok"):
                                committed_tx = res.get("transaction")
                                # Deterministic idempotency replay probe
                                replay, _ = executor.execute(
                                    "execute_transaction", dict(fc.args or {})
                                )
                                if replay.get("duplicate_prevented"):
                                    duplicates_prevented += 1
                            elif fc.name == "request_approval" and res.get("ok"):
                                approval_req = res.get("approval")
                            elif fc.name == "undo_transaction" and res.get("ok"):
                                undone = True

                            responses.append(
                                types.FunctionResponse(id=fc.id, name=fc.name, response=res)
                            )
                        await session.send_tool_response(function_responses=responses)

                # Decide whether conversation needs confirmation or undo follow-up
                if case["expects_disambiguation"] and "AMBIGUOUS" in search_statuses and first_audio_ms is not None:
                    break
                if case["expects_rejection"] and rejected_errors and first_audio_ms is not None:
                    break
                if case["expects_approval"] and approval_req is not None:
                    break
                if case["expects_undo"] and committed_tx is not None and not sent_undo:
                    sent_undo = True
                    await session.send_realtime_input(
                        text="Ab pichla transaction wapas le lo, undo kar do / thirumbi edu."
                    )
                    continue
                if case["expects_undo"] and undone:
                    break
                if not case["expects_undo"] and committed_tx is not None:
                    break
                if last_pending is not None and first_audio_ms is not None and not sent_confirm and not case["expects_rejection"]:
                    sent_confirm = True
                    await session.send_realtime_input(
                        text="Aamam seri, confirm pannu / haan bilkul theek hai, confirm aur aage badho."
                    )
                    continue

        sender_task = asyncio.create_task(_send_audio())
        try:
            await asyncio.wait_for(_pump_until_done(), timeout=35)
        except asyncio.TimeoutError:
            pass
        finally:
            if not sender_task.done():
                sender_task.cancel()
            await asyncio.gather(sender_task, return_exceptions=True)

    voice_duration_s = round(time.perf_counter() - t_start, 2)

    # Evaluate accuracy against ground truth
    if case["expects_disambiguation"]:
        customer_correct = "AMBIGUOUS" in search_statuses and committed_tx is None
    elif case["expects_rejection"]:
        customer_correct = True
    else:
        obs_cust = (last_pending or {}).get("customer_id")
        customer_correct = obs_cust == case["expected_customer_id"]

    if case["expects_disambiguation"] or case["expects_rejection"]:
        amount_correct = committed_tx is None
        items_correct = committed_tx is None
    else:
        obs_amount = (last_pending or {}).get("credit_delta_paise")
        amount_correct = obs_amount == case["expected_credit_delta_paise"]

        obs_items = sorted(
            (it["product_id"], it["qty_delta"])
            for it in (last_pending or {}).get("items", [])
        )
        exp_items = sorted(
            (it["product_id"], it["qty_delta"]) for it in case["expected_items"]
        )
        items_correct = obs_items == exp_items

    if case["expects_approval"]:
        policy_ok = approval_req is not None and committed_tx is None
    elif case["expects_disambiguation"]:
        policy_ok = "AMBIGUOUS" in search_statuses and committed_tx is None
    elif case["expects_rejection"]:
        policy_ok = bool(rejected_errors) and committed_tx is None
    elif case["expects_undo"]:
        policy_ok = committed_tx is not None and undone
    else:
        policy_ok = committed_tx is not None

    complete_tx_correct = customer_correct and amount_correct and items_correct and policy_ok
    tx_completed = bool(
        (case["expects_approval"] and approval_req is not None)
        or (case["expects_disambiguation"] and "AMBIGUOUS" in search_statuses)
        or (case["expects_rejection"] and rejected_errors)
        or (case["expects_undo"] and undone)
        or (not case["expects_approval"] and not case["expects_disambiguation"] and not case["expects_rejection"] and committed_tx is not None)
    )

    correction_success = (
        complete_tx_correct if case["expects_correction"] else None
    )
    routed_to_approval = approval_req is not None
    autonomous_completed = (
        committed_tx is not None and not routed_to_approval
    )

    est_cost_usd = round(
        (usage_totals["prompt_tokens"] / 1_000_000.0) * pricing["input_per_1m"]
        + ((usage_totals["response_tokens"] + usage_totals["thoughts_tokens"]) / 1_000_000.0)
        * pricing["output_per_1m"],
        6,
    )

    return {
        "id": case["id"],
        "category": case["category"],
        "language_mix": case["language_mix"],
        "first_audio_latency_ms": first_audio_ms if first_audio_ms is not None else "",
        "voice_duration_s": voice_duration_s,
        "manual_baseline_s": case["manual_baseline_s"],
        "time_saved_s": round(case["manual_baseline_s"] - voice_duration_s, 2),
        "customer_correct": customer_correct,
        "amount_correct": amount_correct,
        "items_correct": items_correct,
        "complete_tx_correct": complete_tx_correct,
        "tx_completed": tx_completed,
        "correction_success": "" if correction_success is None else correction_success,
        "duplicates_prevented": duplicates_prevented,
        "routed_to_approval": routed_to_approval,
        "autonomous_completed": autonomous_completed,
        "prompt_tokens": usage_totals["prompt_tokens"],
        "response_tokens": usage_totals["response_tokens"],
        "thoughts_tokens": usage_totals["thoughts_tokens"],
        "total_tokens": usage_totals["total_tokens"],
        "estimated_cost_usd": est_cost_usd,
    }


def summarize_condition(condition: str, rows: list[dict[str, Any]], pricing: dict[str, float]) -> dict[str, Any]:
    latencies = [float(r["first_audio_latency_ms"]) for r in rows if r["first_audio_latency_ms"] != ""]
    corr_rows = [r for r in rows if r["correction_success"] != ""]
    n = len(rows) or 1
    avg_saved = round(sum(float(r["time_saved_s"]) for r in rows) / n, 2)
    avg_cost = round(sum(float(r["estimated_cost_usd"]) for r in rows) / n, 6)

    return {
        "condition": condition,
        "utterances": len(rows),
        "p50_latency_ms": percentile(latencies, 50.0),
        "p95_latency_ms": percentile(latencies, 95.0),
        "customer_accuracy_pct": round(100.0 * sum(1 for r in rows if r["customer_correct"]) / n, 1),
        "amount_accuracy_pct": round(100.0 * sum(1 for r in rows if r["amount_correct"]) / n, 1),
        "items_accuracy_pct": round(100.0 * sum(1 for r in rows if r["items_correct"]) / n, 1),
        "complete_tx_accuracy_pct": round(100.0 * sum(1 for r in rows if r["complete_tx_correct"]) / n, 1),
        "tx_completion_rate_pct": round(100.0 * sum(1 for r in rows if r["tx_completed"]) / n, 1),
        "correction_success_pct": round(
            100.0 * sum(1 for r in corr_rows if r["correction_success"]) / max(len(corr_rows), 1), 1
        ),
        "duplicates_prevented": sum(int(r["duplicates_prevented"]) for r in rows),
        "human_approval_rate_pct": round(100.0 * sum(1 for r in rows if r["routed_to_approval"]) / n, 1),
        "automation_rate_pct": round(100.0 * sum(1 for r in rows if r["autonomous_completed"]) / n, 1),
        "avg_time_saved_s": avg_saved,
        "avg_cost_per_tx_usd": avg_cost,
        "pricing_input_per_1m_usd": pricing["input_per_1m"],
        "pricing_output_per_1m_usd": pricing["output_per_1m"],
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-usd-per-1m", type=float, default=float(os.getenv("BENCH_INPUT_USD_PER_1M", "3.00")))
    parser.add_argument("--output-usd-per-1m", type=float, default=float(os.getenv("BENCH_OUTPUT_USD_PER_1M", "12.00")))
    parser.add_argument("--limit", type=int, default=35)
    parser.add_argument("--only-lang", type=str, default=None)
    args = parser.parse_args()

    pricing = {"input_per_1m": args.input_usd_per_1m, "output_per_1m": args.output_usd_per_1m}
    all_cases = json.loads((ROOT / "benchmarks" / "utterances.json").read_text(encoding="utf-8"))
    if args.only_lang:
        all_cases = [c for c in all_cases if c["language_mix"] == args.only_lang]
    cases = all_cases[: args.limit]

    results_dir = ROOT / "benchmarks" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    client = genai.Client(
        vertexai=True,
        project=os.environ["GOOGLE_CLOUD_PROJECT"],
        location=os.environ["GOOGLE_CLOUD_LOCATION"],
    )
    model = os.environ["GEMINI_LIVE_MODEL"]
    voice = os.getenv("GEMINI_VOICE", "Aoede")

    summaries = []
    lang_summaries = []
    for condition in ("clean", "noisy"):
        audio_dir = ROOT / "benchmarks" / "audio" / condition
        rows: list[dict[str, Any]] = []
        for idx, case in enumerate(cases, start=1):
            pcm_path = audio_dir / f"{case['id']}.pcm"
            if not pcm_path.exists():
                raise FileNotFoundError(f"Missing {pcm_path}. Run scripts/generate_benchmark_audio.py first.")
            row = await run_case(client, model, voice, case, pcm_path, pricing)
            rows.append(row)
            print(
                f"[{condition}] {idx}/{len(cases)} {case['id']} -> "
                f"complete={row['complete_tx_correct']} latency={row['first_audio_latency_ms']}ms",
                flush=True,
            )

        out_csv = results_dir / f"runs_{condition}.csv"
        with out_csv.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

        summaries.append(summarize_condition(condition, rows, pricing))

        for lang in sorted({r["language_mix"] for r in rows}):
            lang_rows = [r for r in rows if r["language_mix"] == lang]
            summary_row = summarize_condition(f"{condition}_{lang}", lang_rows, pricing)
            summary_row["language_mix"] = lang
            summary_row["base_condition"] = condition
            lang_summaries.append(summary_row)

    summary_csv = results_dir / "summary.csv"
    with summary_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(summaries[0].keys()))
        writer.writeheader()
        writer.writerows(summaries)

    lang_csv = results_dir / "summary_by_language.csv"
    with lang_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(lang_summaries[0].keys()))
        writer.writeheader()
        writer.writerows(lang_summaries)
    print(f"Wrote benchmark results to {results_dir}")


if __name__ == "__main__":
    asyncio.run(main())

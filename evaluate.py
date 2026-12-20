import argparse
import json
import sys
import time
from pathlib import Path

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the regression cases against a running API and check the outcomes")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--cases", type=Path, default=Path("samples/regression_cases.json"))
    parser.add_argument("--save-dir", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    failed = 0
    totals = {"seconds": 0.0, "llm_calls": 0, "cost_usd": 0.0}
    with httpx.Client(base_url=args.api_url, timeout=args.timeout) as client:
        try:
            client.get("/health").raise_for_status()
        except httpx.HTTPError:
            sys.exit(f"Could not reach the API at {args.api_url}; start it with: uvicorn main:app")

        for case in cases:
            started = time.monotonic()
            problems: list[str] = []
            body = {"event_id": case["event_id"], "run_mode": case.get("run_mode", "full")}
            workflow_id = client.post("/workflows", json=body).raise_for_status().json()["workflow_id"]
            deadline = started + args.timeout
            view = client.get(f"/workflows/{workflow_id}").raise_for_status().json()
            while view["status"] == "running":
                if time.monotonic() > deadline:
                    raise TimeoutError(f"workflow {workflow_id} still {view['status']} after {args.timeout:.0f}s")
                time.sleep(0.5)
                view = client.get(f"/workflows/{workflow_id}").raise_for_status().json()

            for decision in case.get("decisions", []):
                pending = view.get("pending_review") or {}
                if view["status"] != "awaiting_human_review" or pending.get("kind") != decision["at"]:
                    if decision.get("optional"):
                        continue
                    problems.append(f"expected a pause at {decision['at']}, found status={view['status']} kind={pending.get('kind')}")
                    break
                answer = {key: value for key, value in decision.items() if key not in ("at", "optional")} | {
                    "review_id": pending["review_id"]
                }
                view = client.post(f"/workflows/{workflow_id}/resume", json=answer).raise_for_status().json()
                while view["status"] == "running":
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"workflow {workflow_id} still {view['status']} after {args.timeout:.0f}s")
                    time.sleep(0.5)
                    view = client.get(f"/workflows/{workflow_id}").raise_for_status().json()

            history = client.get(f"/workflows/{workflow_id}/history").raise_for_status().json()
            if history["checkpoint_count"] < 2:
                problems.append(f"expected at least 2 checkpoints, found {history['checkpoint_count']}")

            state = view["state"]
            resolution = state.get("product_resolution") or {}
            impact = state.get("impact_assessment") or {}
            draft = state.get("scribe_draft") or {}
            evidence = {item["evidence_id"]: item["excerpt"] for item in (state.get("guideline_retrieval") or {}).get("items", [])}
            steps_succeeded = [entry["node"] for entry in view["trace"] if entry["kind"] == "tool" and entry["status"] == "succeeded"]
            seen = {
                "status": view["status"],
                "validation_status": (state.get("validation") or {}).get("status"),
                "validation_flags": [flag["code"] for flag in (state.get("validation") or {}).get("flags", [])],
                "product_status": resolution.get("status"),
                "product_id": resolution.get("selected_product_id"),
                "registrations_in_scope": sorted(
                    item["registration_id"] for item in resolution.get("registrations", []) if item["in_event_scope"]
                ),
                "evidence": list(evidence),
                "impact_level": impact.get("impact_level"),
                "impact_type": impact.get("impact_type"),
                "ctd_sections": [mapping["section"] for mapping in impact.get("ctd_sections", [])],
                "scribe_status": draft.get("status"),
                "banner": draft.get("banner"),
                "qa_passed": ((state.get("scribe_draft") or {}).get("qa") or {}).get("passed"),
                "steps_succeeded": sorted(set(steps_succeeded)),
                "human_reviews": [review["kind"] for review in state.get("reviews", []) if review["decision"] != "unclear"],
            }
            for key, expected in case["expect"].items():
                rules = {
                    "_in": lambda seen, expected: seen in expected,
                    "_includes": lambda seen, expected: set(expected) <= set(seen or []),
                    "_within": lambda seen, expected: set(seen or []) <= set(expected),
                }
                suffix = next((item for item in rules if key.endswith(item)), None)
                field = key.removesuffix(suffix) if suffix else key
                if field not in seen:
                    problems.append(f"{key}: unknown expectation field")
                    continue
                satisfied = rules[suffix](seen[field], expected) if suffix else seen[field] == expected
                if not satisfied:
                    problems.append(f"{key}: expected {expected}, observed {seen[field]}")

            once = [node for node in steps_succeeded if node in ("validate_event", "retrieve_evidence", "assess_impact", "write_briefing")]
            if len(set(once)) != len(once):
                problems.append(f"a step ran to success more than once: {once}")
            tools_run = [entry["node"] for entry in view["trace"] if entry["kind"] == "tool" and entry["status"] == "succeeded"]
            if tools_run and tools_run[0] != "validate_event":
                problems.append(f"the first tool was {tools_run[0]}, not validate_event")
            cited = [*impact.get("evidence_ids", []), *(ref for mapping in impact.get("ctd_sections", []) for ref in mapping["evidence_ids"])]
            if set(cited) - set(evidence):
                problems.append(f"impact cites evidence that was not retrieved: {sorted(set(cited) - set(evidence))}")
            if any(not mapping["evidence_ids"] for mapping in impact.get("ctd_sections", [])):
                problems.append("a CTD mapping has no evidence")
            if draft.get("status") == "withheld" and (draft["statements"] or draft["required_actions"]):
                problems.append("a withheld draft still released statements")
            if draft.get("status") == "drafted":
                claims = [
                    ("summary", draft["summary_evidence_ids"], draft["summary_citation"]),
                    *((f"statement {index}", item["evidence_ids"], item["citation"]) for index, item in enumerate(draft["statements"], 1)),
                    *((f"action {index}", item["evidence_ids"], item["citation"]) for index, item in enumerate(draft["required_actions"], 1)),
                ]
                for label, evidence_ids, span in claims:
                    if not evidence_ids or set(evidence_ids) - set(evidence):
                        problems.append(f"{label}: missing or unknown evidence {evidence_ids}")
                    elif span is None or span["evidence_id"] not in evidence_ids:
                        problems.append(f"{label}: no citation span inside its cited evidence")
                    elif evidence[span["evidence_id"]][span["start"] : span["end"]] != span["quote"]:
                        problems.append(f"{label}: citation span is not verbatim in {span['evidence_id']}")

            seconds = time.monotonic() - started
            usage = view["usage"]
            totals["seconds"] += seconds
            totals["llm_calls"] += usage["llm_calls"]
            totals["cost_usd"] += usage["cost_usd"]
            failed += bool(problems)
            print(
                f"{'FAIL' if problems else 'PASS'}  {case['name']:<48} status={view['status']:<22} "
                f"{seconds:6.1f}s  llm_calls={usage['llm_calls']:<2} cost=${usage['cost_usd']:.4f}"
            )
            for problem in problems:
                print(f"      - {problem}")
            if args.save_dir:
                args.save_dir.mkdir(parents=True, exist_ok=True)
                (args.save_dir / f"{case['name']}.json").write_text(json.dumps(view, indent=2), encoding="utf-8")

    print(
        f"\n{len(cases) - failed}/{len(cases)} cases passed | {totals['seconds']:.1f}s | "
        f"llm_calls={totals['llm_calls']} | cost=${totals['cost_usd']:.4f}"
    )
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

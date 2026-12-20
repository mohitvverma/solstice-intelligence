import asyncio
import sys
from uuid import uuid4

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from app.core.db.client import open_reference_store
from app.core.settings import config_settings
from app.prompts.agent_prompts import OPENING_PROMPT
from app.service import get_workflow, open_workflow_runtime, run_workflow
from app.utils import FaultInjector


async def main() -> None:
    async with open_reference_store(config_settings.REFERENCE_DB_PATH) as store:
        if not await store.record_counts():
            sys.exit(
                "No reference data is loaded; start the API and run seed_reference_data.py first"
            )
        workflow_id = str(uuid4())
        failures = config_settings.TOOL_RETRY_MAX_RETRIES + 1
        print(
            f"1. Start SYN-1002 with {failures} injected failures in assess_impact (one try + retries)"
        )
        async with open_workflow_runtime(
            store, FaultInjector("assess_impact", failures)
        ) as runtime:
            await run_workflow(
                runtime,
                workflow_id,
                {
                    "workflow_id": workflow_id,
                    "event_id": "SYN-1002",
                    "run_mode": "full",
                    "messages": [
                        HumanMessage(
                            content=OPENING_PROMPT.format(
                                event_id="SYN-1002", run_mode="full"
                            )
                        )
                    ],
                },
            )
            view = await get_workflow(runtime, workflow_id)
        state = view["state"]
        print(f"   status: {view['status']}")
        print(f"   error:  {view['errors'][0]['error'] if view['errors'] else None}")
        print(
            "   kept in the checkpoint: "
            f"validation={state['validation']['status']}, "
            f"product={state['product_resolution']['selected_product_id']}, "
            f"evidence={[item['evidence_id'] for item in state['guideline_retrieval']['items']]}, "
            f"impact={state['impact_assessment']}"
        )
        if view["status"] != "failed":
            sys.exit("expected the workflow to fail on the injected fault")

        print(
            "2. New runtime without the fault (as after a restart); resume from the last checkpoint"
        )
        async with open_workflow_runtime(store, FaultInjector(None, 0)) as runtime:
            await run_workflow(runtime, workflow_id, None)
            view = await get_workflow(runtime, workflow_id)
            print(
                f"   status: {view['status']} ({(view['pending_review'] or {}).get('kind')})"
            )
            if view["pending_review"] is None:
                print("3. This assessment needed no approval")
            else:
                print("3. Approve the impact assessment")
                await run_workflow(
                    runtime,
                    workflow_id,
                    Command(
                        resume={
                            "review_id": view["pending_review"]["review_id"],
                            "reviewer": "demo.reviewer",
                            "response": "Approved, draft the briefing.",
                        }
                    ),
                )
                view = await get_workflow(runtime, workflow_id)
        tools = [entry for entry in view["trace"] if entry["kind"] == "tool"]
        print(
            f"   status: {view['status']}, briefing {view['state']['scribe_draft']['status']}"
        )
        print(
            "   tool steps (each ran to success once; retry_count counts the failed attempts before it):"
        )
        for entry in tools:
            print(
                f"     {entry['node']:<22} {entry['status']:<10} retry_count={entry['retry_count']} ended_at={entry['ended_at']}"
            )
        succeeded = [entry["node"] for entry in tools if entry["status"] == "succeeded"]
        if view["status"] != "completed" or len(succeeded) != len(set(succeeded)):
            sys.exit("recovery did not complete cleanly")
        print(
            f"Recovered workflow {workflow_id}: completed outputs were kept and only assess_impact ran again."
        )


if __name__ == "__main__":
    asyncio.run(main())

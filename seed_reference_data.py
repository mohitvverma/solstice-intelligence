import argparse
import json
import sys
from pathlib import Path

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ask the running API to ingest every file of the reference dataset"
    )
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()

    requests = [
        {
            "request_id": f"{namespace}:{path.name}",
            "pre_signed_url": str(path.resolve()),
            "file_name": path.name,
            "file_type": file_type,
            "namespace_name": namespace,
        }
        for namespace, pattern, file_type in [
            ("products", "product_master.csv", "csv"),
            ("registrations", "registration_master.csv", "csv"),
            ("taxonomy", "ctd_taxonomy.json", "json"),
            ("guidelines", "guidelines/*.json", "json"),
            ("source_documents", "source_documents/*.txt", "txt"),
            ("events", "regulatory_events/*.json", "json"),
        ]
        for path in sorted(args.data_dir.glob(pattern))
    ]
    try:
        response = httpx.post(
            f"{args.api_url}/ingestion/ingest", json=requests, timeout=120
        )
    except httpx.ConnectError:
        sys.exit(
            f"Could not reach the API at {args.api_url}; start it with: uvicorn main:app"
        )
    if response.status_code >= 400:
        sys.exit(f"Ingestion failed with HTTP {response.status_code}\n{response.text}")
    results = response.json()
    print(json.dumps(results, indent=2))
    failed = [item for item in results if item["status"] != "COMPLETED"]
    if failed:
        sys.exit(f"{len(failed)} of {len(results)} files failed to ingest")


if __name__ == "__main__":
    main()

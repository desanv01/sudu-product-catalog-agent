"""Replay the supplied pairs with the starter or the production hybrid search."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from catalog import CatalogService

ROOT = Path(__file__).resolve().parents[1]
QUERIES = ROOT / "eval" / "queries.json"
SOURCE_FILES = ("catalog/service.py", "data/products.json", "eval/queries.json")


def starter_probes(service: CatalogService) -> dict[str, Any]:
    products = service.all_products()
    name_counts = Counter(product["name"] for product in products)
    category_hits = service.search("cable", category="Fasteners")
    return {
        "product_count": len(products),
        "categories": service.list_categories(),
        "category_filter": {
            "query": "cable",
            "requested_category": "Fasteners",
            "returned_categories": sorted({row["category"] for row in category_hits}),
            "returned_ids": [row["id"] for row in category_hits],
        },
        "leading_zero_id_lookups": {
            row["id"]: service.get_product(row["id"])["id"]
            for row in products if row["id"].startswith("0")
        },
        "duplicate_names": {
            name: [
                {key: row[key] for key in ("id", "code", "description")}
                for row in products if row["name"] == name
            ]
            for name, count in name_counts.items() if count > 1
        },
        "unknown_price_ids": [row["id"] for row in products if row["price"] is None],
        "unknown_stock_ids": [row["id"] for row in products if row["stock"] is None],
    }


def _rank_fields(ids: list[str], expected: str) -> dict[str, Any]:
    return {
        "top1_id": ids[0] if ids else None,
        "top5_ids": ids[:5],
        "expected_rank": ids.index(expected) + 1 if expected in ids else None,
        "ranked_ids": ids,
    }


def evaluate(mode: str) -> dict[str, Any]:
    pairs = json.loads(QUERIES.read_text(encoding="utf-8"))
    metadata: dict[str, Any] = {
        "mode": mode,
        "sha256": {
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in SOURCE_FILES
        },
    }
    observations = []
    if mode == "baseline":
        service = CatalogService()
        metadata["starter_probes"] = starter_probes(service)
        pool_size = metadata["starter_probes"]["product_count"]
        for pair in pairs:
            rows = service.search(pair["query"], limit=pool_size)
            ids = [row["id"] for row in rows]
            observations.append({**pair, **_rank_fields(ids, pair["expected_id"])})
    else:
        import sklearn

        from sudu_catalog.services import search as retrieval
        from sudu_catalog.services.catalog import CatalogAdapter

        config = getattr(retrieval, f"{mode.upper()}_CONFIG", None)
        if config is None:
            raise ValueError(f"No frozen search configuration is available for {mode!r}.")
        searcher = retrieval.HybridSearch(CatalogAdapter(), config=config)
        metadata["scikit_learn"] = sklearn.__version__
        metadata["config"] = asdict(config)
        for pair in pairs:
            result = searcher.search(pair["query"])
            ids = [hit["id"] for hit in result["ranking"]]
            selected = result["selected_product"]
            observations.append({
                **pair,
                **_rank_fields(ids, pair["expected_id"]),
                "status": result["status"],
                "decision_reason": result["decision_reason"],
                "selected_id": selected["id"] if selected else None,
                "ranking": result["ranking"],
            })
        category_check = searcher.search("cable", category="Fasteners")
        metadata["category_filter"] = {
            "query": "cable",
            "requested_category": "Fasteners",
            "status": category_check["status"],
            "returned_ids": [hit["id"] for hit in category_check["ranking"]],
        }

    total = len(observations)
    top1 = sum(row["expected_rank"] == 1 for row in observations)
    top5 = sum(row["expected_id"] in row["top5_ids"] for row in observations)
    summary = {"queries": total, "top1_correct": top1, "top5_correct": top5}
    if mode != "baseline":
        summary["decisions"] = dict(sorted(Counter(row["status"] for row in observations).items()))
        summary["selected_correctly"] = sum(row["selected_id"] == row["expected_id"] for row in observations)
    return {**metadata, "summary": summary, "predictions": observations}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("baseline", "v1", "v2"), required=True)
    parser.add_argument("--output", type=Path, help="Write JSON evidence to this file.")
    args = parser.parse_args()
    try:
        evaluation = evaluate(args.mode)
    except ValueError as error:
        parser.error(str(error))
    evidence = json.dumps(evaluation, ensure_ascii=True, indent=2) + "\n"
    if args.output:
        args.output.write_text(evidence, encoding="utf-8")
        print(json.dumps(evaluation["summary"], sort_keys=True))
    else:
        print(evidence, end="")


if __name__ == "__main__":
    main()

"""Read catalog records through the supplied public service API."""

from copy import deepcopy
from pathlib import Path
from typing import Any

from catalog import CatalogService, ProductNotFound


class CatalogAdapter:
    def __init__(self, products_path: str | Path | None = None):
        self._service = CatalogService(products_path)

    def get(self, product_id: str) -> dict[str, Any] | None:
        try:
            return deepcopy(self._service.get_product(product_id))
        except ProductNotFound:
            return None

    def all_products(self, category: str | None = None) -> list[dict[str, Any]]:
        rows = self._service.all_products()
        if category is not None:
            category_key = category.strip().casefold()
            rows = [row for row in rows if row["category"].casefold() == category_key]
        return deepcopy(rows)

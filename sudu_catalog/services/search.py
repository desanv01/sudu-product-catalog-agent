"""Deterministic lexical and TF-IDF ranking with a separate selection policy."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer

from .catalog import CatalogAdapter

_DASHES = str.maketrans({dash: "-" for dash in "‐‑‒–—−"})
_WORD = re.compile(r"[a-z]+|\d+(?:\.\d+)?")
_UNITS = {
    "amps": "a",
    "amp": "a",
    "amperes": "a",
    "watt": "w",
    "watts": "w",
    "volt": "v",
    "volts": "v",
    "millimetre": "mm",
    "millimetres": "mm",
    "millimeter": "mm",
    "millimeters": "mm",
    "metre": "m",
    "metres": "m",
    "meter": "m",
    "meters": "m",
    "inches": "inch",
}
_STOP_WORDS = frozenset("a an and by for i in me of please the to with x".split())
_NO_MATCH = "No matching products. Try a product code, material, or dimension."
_DOMAIN_ALIASES = tuple(
    re.compile(r"\b(?:" + "|".join(forms) + r")\b")
    for forms in (
        ("hard hats?", "safety helmets?"),
        ("vented", "vents?"),
        ("door bells?", "doorbells?"),
        ("tape measures?", "measuring tapes?"),
        ("coax cables?", "coaxial cables?"),
    )
)


def _text_key(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).translate(_DASHES).casefold()
    return " ".join(value.split())


def _tokens(text: str) -> list[str]:
    # Keep decimals intact and canonicalize mm, W, A, and similar units.
    # X between digits separates dimensions rather than becoming a search term.
    text = re.sub(r"(?<=\d)\s*[x×]\s*(?=\d)", " ", _text_key(text))
    words = _WORD.findall(text)
    tokens = []
    for index, word in enumerate(words):
        if word[0].isdigit():
            whole, _, fraction = word.partition(".")
            fraction = fraction.rstrip("0")
            tokens.append(f"{whole}.{fraction}" if fraction else whole)
        elif word == "a" and index and words[index - 1][0].isdigit():
            tokens.append(word)
        elif word not in _STOP_WORDS:
            tokens.append(_UNITS.get(word, word))
    return tokens


def _compact(text: str) -> str:
    return "".join(character for character in _text_key(text) if character.isalnum())


def _alias_forms(text: str) -> dict[re.Pattern[str], set[str]]:
    text = " ".join(_text_key(text).replace("-", " ").split())
    return {concept: set(forms) for concept in _DOMAIN_ALIASES if (forms := concept.findall(text))}


@dataclass(frozen=True)
class SearchConfig:
    version: str = "v1"
    tfidf_weight: float = 0.45
    name_overlap_weight: float = 0.30
    code_overlap_weight: float = 0.10
    token_overlap_weight: float = 0.20
    exact_name_weight: float = 0.55
    exact_code_weight: float = 0.95
    exact_id_weight: float = 1.20
    candidate_floor: float = 0.15
    selection_threshold: float = 0.53
    selection_margin: float = 0.11


V1_CONFIG = SearchConfig()


@dataclass(frozen=True)
class _AliasSearchConfig(SearchConfig):
    version: str = "v2"
    domain_alias_weight: float = 0.30


V2_CONFIG = _AliasSearchConfig()


@dataclass(frozen=True)
class _Product:
    id: str
    code: str
    name: str
    category: str
    label: str
    name_key: str
    code_key: str
    name_tokens: frozenset[str]
    code_tokens: frozenset[str]
    tokens: frozenset[str]
    document: str

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> _Product:
        name = row["name"]
        code = row["code"]
        description = row["description"]
        description_lead = description.partition(",")[0].partition(". ")[0].strip()
        document = f"{name} {description} {code}"
        return cls(
            id=row["id"],
            code=code,
            name=name,
            category=row["category"].casefold(),
            label=(description_lead[:83].rstrip() + "…")
            if len(description_lead) > 84 else description_lead,
            name_key=_text_key(name),
            code_key=_compact(code),
            name_tokens=frozenset(_tokens(name)),
            code_tokens=frozenset(_tokens(code)),
            tokens=frozenset(_tokens(document)),
            document=document,
        )


class HybridSearch:
    def __init__(self, catalog: CatalogAdapter, config: SearchConfig = V2_CONFIG):
        self._catalog = catalog
        self.config = config
        self._products = [_Product.from_row(row) for row in catalog.all_products()]
        self._name_counts = Counter(product.name_key for product in self._products)
        self._product_aliases = (
            {product.id: _alias_forms(product.document) for product in self._products}
            if isinstance(config, _AliasSearchConfig) else {}
        )
        self._vectorizer = TfidfVectorizer(
            tokenizer=_tokens,
            token_pattern=None,
            lowercase=False,
            binary=True,
            ngram_range=(1, 2),
        )
        self._matrix = (
            self._vectorizer.fit_transform(product.document for product in self._products)
            if self._products else None
        )

    def _rank(self, query: str, category: str | None) -> list[dict[str, Any]]:
        query_tokens = set(_tokens(query))
        if self._matrix is None or not query_tokens:
            return []

        query_key = _text_key(query)
        compact_query = _compact(query)
        category_key = category.strip().casefold() if category is not None else None
        vector = self._vectorizer.transform([query])
        similarities = (self._matrix @ vector.T).toarray().ravel()
        count = len(query_tokens)
        config = self.config
        query_aliases = _alias_forms(query) if isinstance(config, _AliasSearchConfig) else {}
        ranked = []
        for product, similarity in zip(self._products, similarities, strict=True):
            if category_key is not None and product.category != category_key:
                continue
            shared = query_tokens & product.tokens
            raw = {
                "tfidf": float(similarity),
                "name_overlap": len(query_tokens & product.name_tokens) / count,
                "code_overlap": len(query_tokens & product.code_tokens) / count,
                "token_overlap": len(shared) / count,
                "exact_name": float(query_key == product.name_key),
                "exact_code": float(compact_query == product.code_key),
                "exact_id": float(query_key == _text_key(product.id)),
            }
            if isinstance(config, _AliasSearchConfig):
                product_aliases = self._product_aliases[product.id]
                raw["domain_alias"] = sum(
                    forms.isdisjoint(product_aliases[concept])
                    for concept, forms in query_aliases.items()
                    if concept in product_aliases
                ) / max(1, len(query_aliases))
            score = sum(value * getattr(config, f"{key}_weight") for key, value in raw.items())
            if score < config.candidate_floor:
                continue
            ranked.append({
                "id": product.id,
                "code": product.code,
                "name": product.name,
                "label": product.label,
                "score": round(score, 8),
                "components": {key: round(value, 8) for key, value in raw.items()},
                "matched_tokens": sorted(shared),
            })
        return sorted(ranked, key=lambda hit: (-hit["score"], hit["id"]))

    def _select(self, ranked: list[dict[str, Any]]) -> tuple[str, str]:
        if not ranked:
            return "no_results", "no_candidate_above_floor"
        best = ranked[0]
        if best["components"]["exact_code"] and any(
            hit["components"]["exact_code"] for hit in ranked[1:]
        ):
            return "needs_clarification", "duplicate_code"
        name = _text_key(best["name"])
        if not best["components"]["exact_code"] and self._name_counts[name] > 1:
            for hit in ranked[1:]:
                if _text_key(hit["name"]) == name and hit["matched_tokens"] == best["matched_tokens"]:
                    return "needs_clarification", "same_name_without_distinguishing_terms"
        if best["score"] < self.config.selection_threshold:
            return "needs_clarification", "below_selection_threshold"
        if len(ranked) > 1 and best["score"] - ranked[1]["score"] < self.config.selection_margin:
            return "needs_clarification", "insufficient_lead"
        if best["components"]["exact_id"]:
            return "selected", "exact_id"
        return "selected", "threshold_and_lead_met"

    def search(self, query: str, category: str | None = None) -> dict[str, Any]:
        ranked = self._rank(query, category)
        status, reason = self._select(ranked)
        result: dict[str, Any] = {
            "status": status,
            "candidates": [
                {key: hit[key] for key in ("id", "code", "name", "label", "score")}
                for hit in ranked[:5]
            ],
            "selected_product": None,
            "decision_reason": reason,
            "ranking": ranked,
        }
        if status == "selected":
            result["selected_product"] = self._catalog.get(ranked[0]["id"])
        elif status == "needs_clarification":
            result["question"] = "Which product should I use? You can give its ID, code, or distinguishing detail."
        else:
            result["message"] = _NO_MATCH
        return result

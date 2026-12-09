"""Regression checks for retrieval over the unchanged starter catalog."""

import unittest

from sudu_catalog.services.catalog import CatalogAdapter
from sudu_catalog.services.search import HybridSearch, V1_CONFIG, V2_CONFIG


class CatalogSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = CatalogAdapter()
        cls.search = HybridSearch(cls.catalog, config=V1_CONFIG)

    def test_authoritative_lookup_preserves_string_ids_and_unknown_values(self):
        self.assertEqual(self.catalog.get("0090012")["id"], "0090012")
        self.assertIsNone(self.catalog.get("90012"))
        self.assertIsNone(self.catalog.get("0090012")["price"])
        self.assertIsNone(self.catalog.get("P-0008")["stock"])
        self.assertIsNone(self.catalog.get("P-9999"))

    def test_adapter_returns_an_independent_record(self):
        product = self.catalog.get("P-0017")
        product["price"] = 1000
        self.assertEqual(self.catalog.get("P-0017")["price"], 1.30)

    def test_same_name_remains_ambiguous_and_offers_both_materials(self):
        result = self.search.search("Cable Gland PG16")
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(result["decision_reason"], "same_name_without_distinguishing_terms")
        self.assertIsNone(result["selected_product"])
        self.assertIn("question", result)
        self.assertEqual(
            {hit["id"]: hit["label"] for hit in result["candidates"][:2]},
            {"P-0017": "Nylon cable gland", "P-0018": "Brass cable gland"},
        )
        self.assertEqual(result, self.search.search("Cable Gland PG16"))

    def test_exact_sku_selects_the_authoritative_bolt(self):
        result = self.search.search("FST-HB-M12X50")
        self.assertEqual(result["status"], "selected")
        self.assertEqual(result["selected_product"], self.catalog.get("P-0001"))
        self.assertEqual(result["ranking"][0]["components"]["exact_code"], 1)

    def test_exact_sku_trims_catalog_whitespace(self):
        result = self.search.search("CBL-PVC-25")
        self.assertEqual(result["status"], "selected")
        self.assertEqual(result["selected_product"]["id"], "P-0011")

    def test_duplicate_normalized_codes_require_clarification(self):
        for query, ids in (
            ("MCB-63A-C", {"P-0023", "P-0024"}),
            ("SW-2G-13A", {"P-0030", "P-0031"}),
        ):
            with self.subTest(query=query):
                result = self.search.search(query)
                self.assertEqual(result["decision_reason"], "duplicate_code")
                self.assertEqual({hit["id"] for hit in result["candidates"][:2]}, ids)

    def test_category_eligibility_is_applied_before_selection(self):
        result = self.search.search("cable", category="Fasteners")
        self.assertEqual(result["status"], "no_results")
        self.assertEqual(result["candidates"], [])
        result = self.search.search("cable", category="cables & wiring")
        self.assertEqual(len(result["candidates"]), 5)
        for hit in result["ranking"]:
            self.assertEqual(self.catalog.get(hit["id"])["category"], "Cables & Wiring")

    def test_dimensions_and_units_keep_product_variants_distinct(self):
        result = self.search.search("armoured cable 6 millimetres")
        self.assertEqual(result["selected_product"]["id"], "P-0022")
        result = self.search.search("18 watt led panel")
        self.assertEqual(result["selected_product"]["id"], "P-0032")

    def test_low_ranking_confidence_and_no_match_have_distinct_outcomes(self):
        uncertain = self.search.search("hex bolt m12 50")
        self.assertEqual(uncertain["status"], "needs_clarification")
        self.assertEqual(uncertain["decision_reason"], "insufficient_lead")
        self.assertEqual(uncertain["candidates"][0]["id"], "P-0001")
        result = self.search.search("zambonistickle")
        self.assertEqual(result["status"], "no_results")
        self.assertEqual(result["candidates"], [])
        self.assertIn("dimension", result["message"])

    def test_default_v2_combines_aliases_and_keeps_the_confidence_gate(self):
        search = HybridSearch(self.catalog)
        self.assertEqual(search.config, V2_CONFIG)
        query = "hard-hat with vents"
        result = search.search(query)
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(result["decision_reason"], "below_selection_threshold")
        self.assertIsNone(result["selected_product"])
        self.assertEqual(
            [(hit["id"], hit["components"]["domain_alias"]) for hit in result["ranking"]],
            [("P-0049", 1.0), ("P-0051", 0.0), ("P-0048", 0.5)],
        )
        self.assertEqual(result["ranking"][0]["score"], V2_CONFIG.domain_alias_weight)
        frozen = self.search.search(query)["ranking"][0]
        self.assertEqual(frozen["id"], "P-0051")
        self.assertNotIn("domain_alias", frozen["components"])

    def test_v2_aliases_require_a_distinct_whole_phrase(self):
        search = HybridSearch(self.catalog, config=V2_CONFIG)
        for query, alias_score in (("coax cable", 1.0), ("coaxial cable", 0.0), ("precoax cable", 0.0)):
            with self.subTest(query=query):
                result = search.search(query)
                coax = next(hit for hit in result["ranking"] if hit["id"] == "P-0016")
                self.assertEqual(coax["components"]["domain_alias"], alias_score)

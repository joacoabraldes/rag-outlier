# -*- coding: utf-8 -*-
"""Tests for retrieval fallback behavior in chat pipeline."""

import unittest
import os

os.environ.setdefault("OPENAI_API_KEY", "test-key")

from api import routes


class RetrievalFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_without_filters_when_filtered_query_returns_no_chunks(self):
        calls = []

        async def fake_query_chunks_async(query, k, where):
            calls.append({"query": query, "k": k, "where": where})
            if where is not None:
                return []
            return [{"id": "chunk-1", "text": "dolar", "metadata": {}}]

        original = routes.query_chunks_async
        routes.query_chunks_async = fake_query_chunks_async
        try:
            chunks, used_fallback = await routes._retrieve_chunks_with_filter_fallback(
                retrieval_query="valor del dolar",
                where={"topic_tag_1": {"$in": ["tipo_cambio"]}},
            )
        finally:
            routes.query_chunks_async = original

        self.assertTrue(used_fallback)
        self.assertEqual(2, len(calls))
        self.assertEqual({"topic_tag_1": {"$in": ["tipo_cambio"]}}, calls[0]["where"])
        self.assertIsNone(calls[1]["where"])
        self.assertEqual(1, len(chunks))


if __name__ == "__main__":
    unittest.main()

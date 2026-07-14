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

    async def test_keeps_explicit_file_filter_when_combined_filter_returns_no_chunks(self):
        """Archivos con evidencia en la query sobreviven; sección/topic (conjeturas LLM) se descartan."""
        calls = []
        where = {
            "$and": [
                {"source_file": {"$in": ["LCD_20260609.pdf"]}},
                {"section": {"$in": ["resumen"]}},
            ]
        }

        async def fake_query_chunks_async(query, k, where, similarity_threshold=None):
            calls.append({"where": where, "similarity_threshold": similarity_threshold})
            if where == {"source_file": {"$in": ["LCD_20260609.pdf"]}}:
                return [{"id": "chunk-1", "text": "inflacion", "metadata": {}}]
            return []

        original = routes.query_chunks_async
        routes.query_chunks_async = fake_query_chunks_async
        try:
            chunks, used_fallback = await routes._retrieve_chunks_with_filter_fallback(
                retrieval_query="que dice de inflacion",
                where=where,
                explicit_files=["LCD_20260609.pdf"],
            )
        finally:
            routes.query_chunks_async = original

        self.assertTrue(used_fallback)
        self.assertEqual(2, len(calls))
        self.assertEqual(where, calls[0]["where"])
        self.assertEqual({"source_file": {"$in": ["LCD_20260609.pdf"]}}, calls[1]["where"])
        # Dentro de un archivo pedido por el usuario no se aplica el piso.
        self.assertEqual(0.0, calls[1]["similarity_threshold"])
        self.assertEqual(1, len(chunks))

    async def test_llm_guessed_file_does_not_lock_the_fallback(self):
        """Un source_file_in alucinado por el LLM (sin explicit_files) no encierra el retry en ese archivo."""
        calls = []
        where = {
            "$and": [
                {"source_file": {"$in": ["IE_20260422.pdf"]}},
                {"section": {"$in": ["fx"]}},
            ]
        }

        async def fake_query_chunks_async(query, k, where, similarity_threshold=None):
            calls.append({"where": where})
            if where is None:
                return [{"id": "chunk-1", "text": "mep", "metadata": {}}]
            return []

        original = routes.query_chunks_async
        routes.query_chunks_async = fake_query_chunks_async
        try:
            chunks, used_fallback = await routes._retrieve_chunks_with_filter_fallback(
                retrieval_query="que paso con el dolar y el MEP",
                where=where,
                explicit_files=[],
            )
        finally:
            routes.query_chunks_async = original

        self.assertTrue(used_fallback)
        # Sin evidencia en la query, se salta el retry file-locked y va directo a sin-filtros.
        self.assertEqual(2, len(calls))
        self.assertEqual(where, calls[0]["where"])
        self.assertIsNone(calls[1]["where"])
        self.assertEqual(1, len(chunks))


if __name__ == "__main__":
    unittest.main()

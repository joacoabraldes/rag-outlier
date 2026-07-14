#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI de ingesta incremental — mismo runner que POST /reindex.

Usage:
    python scripts/ingest.py                     # incremental contra el bucket GCS
    python scripts/ingest.py --force             # reprocesa todo
    python scripts/ingest.py --pdf-dir ./docs    # modo dev: directorio local
    python scripts/ingest.py --skip-tags --skip-sections
    python scripts/ingest.py --reset             # TRUNCATE outlier_chunks antes
"""

import argparse
import json
import sys
from pathlib import Path

# Add project root to path so core modules are importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv()

from core.vectorstore import truncate_collection
from ingestion.runner import IngestLockedError, run_ingest


def main():
    parser = argparse.ArgumentParser(
        description="Ingesta incremental de PDFs (GCS o directorio local) a Postgres + pgvector"
    )
    parser.add_argument(
        "--pdf-dir",
        default=None,
        help="Modo dev: indexar un directorio local en lugar del bucket GCS",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reprocesar todos los PDFs ignorando el manifest",
    )
    parser.add_argument(
        "--skip-tags",
        action="store_true",
        help="Omitir extracción de topic tags (más rápido, sin llamadas a OpenAI)",
    )
    parser.add_argument(
        "--skip-sections",
        action="store_true",
        help="Omitir clasificación de secciones (todos los chunks quedan como 'resumen')",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="TRUNCATE outlier_chunks antes de indexar (implica --force)",
    )
    args = parser.parse_args()

    if args.reset:
        n = truncate_collection()
        print(f"outlier_chunks vaciada ({n} filas eliminadas).\n")
        args.force = True

    try:
        summary = run_ingest(
            force=args.force,
            pdf_dir=args.pdf_dir,
            skip_tags=args.skip_tags,
            skip_sections=args.skip_sections,
        )
    except IngestLockedError as e:
        print(f"ABORTADO: {e}")
        sys.exit(1)

    print("\n" + json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["errors"]:
        sys.exit(2)


if __name__ == "__main__":
    main()

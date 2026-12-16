"""
pytest configuration for all tests.

Ensures that modules from services/api are importable from anywhere in the test suite.
"""

import sys
from pathlib import Path

# Add services/api to path so imports like 'from rag_pipeline import retrieve' work
services_api_path = str(Path(__file__).resolve().parents[1] / "services" / "api")
if services_api_path not in sys.path:
    sys.path.insert(0, services_api_path)

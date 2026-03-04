"""conftest.py – Add project root to sys.path so tests can import root modules."""
import sys
from pathlib import Path

# Insert the project root (one level up from the tests/ directory) at the front of sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

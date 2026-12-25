"""Campus Knowledge OS API package."""
from pathlib import Path
import sys

# The shared `processing` package sits beside `backend/`. Make it importable
# when a command is started from `backend/`, as the documentation describes.
_repository_root = str(Path(__file__).resolve().parents[2])
if _repository_root not in sys.path:
    sys.path.append(_repository_root)

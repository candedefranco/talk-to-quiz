import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "functions"))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")

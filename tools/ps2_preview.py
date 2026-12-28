"""PyInstaller runtime hook for the standalone simulation preview only."""
import sys
from pathlib import Path

sys._qdeck_ps2_preview = True
sys.argv[1:] = ["--keyboard-demo", "--dry-run", "--no-elevate", "--config",
                str(Path(sys.executable).with_name("keyboard-preview.json"))]

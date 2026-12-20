"""Validate all exported brand assets without writing files."""
import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("generate.py")))["verify"]()

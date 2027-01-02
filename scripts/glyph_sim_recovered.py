"""Compatibility launcher for the installed glyph-sim command."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from glyph.verified_sim_cli import main,strict_json
if __name__=='__main__':sys.exit(main())

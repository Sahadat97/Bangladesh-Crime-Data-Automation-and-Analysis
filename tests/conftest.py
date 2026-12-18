import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
for sub in ("scraper", "app"):
    sys.path.insert(0, str(ROOT / sub))

MASTER_PATH = ROOT / "data" / "bd_crime_monthly_master_paddle.csv"

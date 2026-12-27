"""Read local configuration without importing personal settings from the repository."""
import json
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
FILE = ROOT / 'household_config.json'
CONFIG = json.loads(FILE.read_text(encoding='utf-8')) if FILE.is_file() else {}
PRIMARY = CONFIG.get('primary', 'Chequing')
TIMEZONE = CONFIG.get('timezone', 'America/Toronto')
ZoneInfo(TIMEZONE)
WEATHER = CONFIG.get('toronto_weather') is True
STEPS = CONFIG.get('steps')
WATER = CONFIG.get('water_ml')
for value in (STEPS, WATER):
    if value is not None and (type(value) != int or value < 0):
        raise ValueError('Targets must be nonnegative whole numbers or null.')
STEP_LABEL = f' / {STEPS:,}' if STEPS else ''
PAY_DATES = tuple(sorted({date.fromisoformat(s) for s in CONFIG.get('pay_dates', [])}))
ACTIVE_PAY = PAY_DATES[:CONFIG.get('pay_count')]
PERIODS = CONFIG.get('periods', {})
for period, amounts in PERIODS.items():
    date.fromisoformat(period + '-01')
    if len(amounts) != 4 or any(type(n) != int for n in amounts):
        raise ValueError('Each forecast month requires four integer cent amounts.')
PLAN_START = min(PERIODS)+'-01' if PERIODS else ''
CLAIM = CONFIG.get('linked_claim')
RULES = None
if CONFIG.get('local_rules'):
    import private_rules as RULES


def legacy(db):
    batch = CONFIG.get('old_batch')
    return bool(batch and db.execute('SELECT 1 FROM imports WHERE batch=?', (batch,)).fetchone())


def has_plan(db):
    return PERIODS and (not CONFIG.get('old_batch') or legacy(db))


def require_installation():
    if not FILE.is_file() or (ROOT/'.git').exists():
        raise RuntimeError('Use setup_household.py with a new directory outside the source repository.')
    for name in ('nutrition.json', 'cart.json', 'inventory.json', 'review_schedule.json'):
        if not (ROOT/name).is_file():
            raise RuntimeError('Missing local file '+name+'. Restore a consistent backup before opening.')

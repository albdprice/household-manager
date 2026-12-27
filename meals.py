"""Read-only Week 1 planner. The kitchen catalogue supplies weekly quantities."""
import json
import math
from collections import Counter
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
import preferences as pref
RECIPES = pref.CONFIG.get("menu", [])
NUTRIENTS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sodium_mg")
SAFETY = """<article><h3>Portion and store</h3>
<p>Weigh each cooked component separately, subtract the container weight and divide by the number of portions. Label shallow containers with the meal and date. Refrigerate promptly once steaming stops. Discard food left out for more than two hours.</p>
<p>Keep only the next two days of cooked meals in the fridge. Freeze the rest promptly. Thaw in the fridge and reheat to 74°C throughout, checking with a digital thermometer. Bring sauces to a rolling boil while stirring.</p>
<p>Health Canada · <a href="https://www.canada.ca/en/health-canada/services/general-food-safety-tips/safe-internal-cooking-temperatures.html">Cooking temperatures</a> · <a href="https://www.canada.ca/en/health-canada/services/general-food-safety-tips/food-safety-tips-leftovers.html">Leftovers</a></p></article>"""


def _read(filename):
    return json.loads((ROOT / filename).read_text(encoding="utf-8"))


def _amount(n, unit):
    return f"{n:,.1f}".removesuffix(".0") + " " + escape(unit)


def _table(headers, rows):
    return ('<div style="overflow-x:auto"><table><thead><tr>'
            + ''.join(f'<th scope="col">{h}</th>' for h in headers)
            + '</tr></thead><tbody>'
            + ''.join('<tr>' + ''.join(f'<td>{x}</td>' for x in row) + '</tr>' for row in rows)
            + '</tbody></table></div>')


def _forecast(foods, required):
    cart = _read("cart.json")
    stock = Counter()
    pending = bool(cart["lines"])
    for event in _read("inventory.json")["events"]:
        if event["type"] == "receipt":
            stock.update(event["amounts"])
            if event["id"] == cart["id"]:
                pending = False
        else:
            stock[event["id"]] += event["delta"]
    if pending:
        for item in cart["lines"]:
            key = item["id"]
            stock[key] += item.get("amount", item["packs"] * foods[key]["pack"])
    short = []
    for key, need in required.items():
        gap = need - stock[key]
        if gap > 1e-8:
            food = foods[key]
            short.append((escape(food["name"]), _amount(gap, food["unit"]),
                          math.ceil(gap / food["pack"])))
    basis = "Includes the proposed cart as well as logged stock. Delivery is unconfirmed." if pending else "Uses only recorded quantities."
    result = _table(("Shortfall", "Missing", "Packs to add"), short) if short else "<p>All planned ingredients appear covered by quantity.</p>"
    return f"<article><h3>Stock check</h3><p>{basis} Check estimated pack sizes, drained weights and freshness. This preview leaves inventory unchanged.</p>{result}</article>"


def render(days=7):
    """Build a standalone HTML fragment. days is the number of portions of each meal."""
    if type(days) is not int or not 1 <= days <= 7:
        raise ValueError("Choose 1 to 7 days.")
    foods = _read("nutrition.json")["foods"]
    if not RECIPES:
        return '<article><h3>No active menu</h3><p>Start with Products and Recipes. A saved recipe does not change inventory or your active menu.</p></article>'
    required = Counter()
    nutrients = []
    cards = []
    for meal, title, keys, split, method in RECIPES:
        rows = []
        values = []
        tentative = False
        for key in keys.split():
            food = foods[key]
            unit = food["unit"]
            qty = food["weekly_use"] * split.get(key, 1) / 7
            if not qty:
                continue
            required[key] += qty * days
            label = food.get("label") or {}
            if not label:
                status = "Missing"
            elif unit != label["unit"]:
                status = "Check units"
                label = {}
            elif label.get("source") != "User label":
                status = "Verify"
                tentative = True
            else:
                status = "On file"
            values.append({k: label[k] * qty / label["serving"]
                           for k in NUTRIENTS if label.get(k) is not None})
            rows.append((escape(food["name"]), _amount(qty, unit),
                         _amount(qty * days, unit), status))
        totals = []
        for nutrient in NUTRIENTS:
            if values and all(nutrient in v for v in values):
                totals.append(("≈ " if tentative else "") + f"{sum(v[nutrient] for v in values):.1f}")
            else:
                totals.append("—")
        nutrients.append((escape(meal), f"{sum(bool(v) for v in values)} / {len(values)}", *totals))
        steps = "".join(f"<li>{escape(step)}</li>" for step in method)
        table = _table(("Ingredient", "One portion", f"Batch × {days}", "Label"), rows)
        cards.append(f"<article><details><summary><strong>{escape(meal)}</strong> · {escape(title)}</summary>{table}<ol>{steps}</ol></details></article>")
    nutrition = _table(("Meal", "Labels", "kcal", "Protein (g)", "Carbs (g)", "Fat (g)", "Fibre (g)", "Sodium (mg)"), nutrients)
    note = escape(foods.get("pasta",{}).get("note", ""))
    return f"""<h2>Week 1 · {days} portion{'s' if days != 1 else ''} per meal</h2>
    <p>Open a meal for quantities and directions. Weigh meat raw, grains and pasta dry, and beans drained. {escape(pref.CONFIG.get("meal_note",""))}</p>
    <p>Check allergens on the actual packages. {note}</p>
    {''.join(cards)}
    {_forecast(foods, required)}
    <article><h3>Nutrition per portion</h3>
    <p>The label count shows how many ingredients have data. A dash means at least one ingredient lacks that nutrient. ≈ includes a provisional product match. {escape(pref.CONFIG.get("food_note",""))}</p>
    {nutrition}</article>{SAFETY}"""

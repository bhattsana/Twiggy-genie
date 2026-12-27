"""Questions about a dish (ingredients, allergens, portion, price). Answered from data only, never by a model."""
import re
from sqlalchemy import select
from . import service
from .db import Dish, Restaurant, Session

# "don't add / don't order" applies to items in general, not "don't add onions"
NO_CHANGES = re.compile(
    r"\b(do not|don'?t|without) add(ing)? (anything|it|this|that|them|items?|(\w+ ){0,3}(to )?(my |the )?cart)\b"
    r"|\b(only|just) (provide |give me |want )?(the )?(information|info|details)\b|\bjust (asking|checking)\b"
    r"|\bcart (me|mein) (add )?mat\b")
# the whole "do not ... cart/order" clause, removed before classifying so its words don't count
PROHIBITION = re.compile(r"\b(do not|don'?t)\b[^.?!]*\b(cart|order)\b[^.?!]*")
QUESTION = re.compile(
    r"ingredient|allergen|allerg(y|ic) info|contain|cross.?contaminat|peanut.?free|[a-z]+[- ]free\?|"
    r"\b(does|is|are|do)\b.{0,60}\b(have|free|safe|jain|veg|vegetarian|spicy|open|enough)\b|enough for|sufficient|"
    r"\bserves?\b|portion|how many people|how much (is|does|for)|price of|listed price|what'?s in|what is in|"
    r"\bverify\b|confirm whether|check whether|tell me (about|whether|if)")
RECOMMEND = re.compile(r"\b(recommend|suggest|options?|something|anything good|find me|show me|get me|i want|i'd like)\b")
ASKED = {"peanut": "peanut", "groundnut": "peanut", "tree nut": "tree_nut", "cashew": "tree_nut", "almond": "tree_nut",
         "dairy": "dairy", "milk": "dairy", "gluten": "gluten", "wheat": "gluten", "soy": "soy", "soya": "soy",
         "egg": "egg", "shellfish": "shellfish", "prawn": "shellfish", "sesame": None, "mustard": None, "fish": None}


def base_name(name: str) -> str:
    return re.sub(r"\s*\(.*?\)", "", name).strip().lower()


def mentions(text: str, phrase: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))


def find_subject(text: str, city: str, about: list[str]):
    """Return (restaurant or None, matching dish rows). Read-only catalogue lookup."""
    with Session() as db:
        place = next((r for r in db.scalars(select(Restaurant)) if mentions(text, r.name.lower())), None)
        q = select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)
        q = q.where(Restaurant.id == place.id) if place else q.where(Restaurant.city == city)
        rows = db.execute(q.order_by(Dish.id)).all()
        names = {base_name(d.name) for d, _ in rows if mentions(text, base_name(d.name))}
        if names:
            longest = max(names, key=len)
            hits = [(d, r) for d, r in rows if base_name(d.name) == longest]
            previous = [(d, r) for d, r in hits if d.id in about]
            return place, (previous if previous and not place else hits)
        if about and re.search(r"\b(it|this|that|the dish)\b", text):
            return place, [(d, r) for d, r in db.execute(
                select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id).where(Dish.id.in_(about)))]
        return place, []


def is_question(text: str, has_subject: bool) -> bool:
    stripped = PROHIBITION.sub(" ", text)
    stripped = re.sub(r"before (i )?order(ing)?( anything)?", " ", stripped)
    if not QUESTION.search(stripped) or re.search(r"\b(my )?cart\b", stripped):
        return False
    if has_subject:
        return True
    # with no dish or restaurant to point at, only a clear ingredient or allergen question counts
    return bool(re.search(r"ingredient|allergen|contaminat|\b(does|is) (it|this|that|the dish)\b", stripped)
                and not RECOMMEND.search(stripped))


def answer(user, text: str, rows, menu_ids: set[str], delivery: int | None) -> str:
    """Facts for each matching menu entry, with what is unknown said plainly."""
    r = rows[0][1]
    lines = [f"{rows[0][0].name.split(' (')[0]} at {r.name} ({r.city})" + ("" if r.is_open else ", currently closed") + ":"]
    for d, _ in rows:
        listed = ", ".join(d.allergens).replace("_", " ") or "none"
        line = f"• {d.name}: ₹{d.price}. Listed allergens: {listed}."
        if d.id not in menu_ids and (reason := service.violation(user, d)):
            line += f" Not for you: it {reason}."
        if line not in lines:  # the menu can list identical entries
            lines.append(line)
    text = PROHIBITION.sub(" ", text)
    asked = dict.fromkeys((word, code) for word, code in ASKED.items() if re.search(rf"\b{word}s?\b", text))
    for word, code in {code or word: (word, code) for word, code in asked}.values():
        label = (code or word).replace("_", " ")
        if code is None:
            lines.append(f"{label.title()}: our data doesn't track it, so I can't tell you either way.")
        elif any(code in d.allergens for d, _ in rows):
            found = [d.name for d, _ in rows if code in d.allergens]
            lines.append(f"{label.title()}: listed as an allergen in {', '.join(found)}. Avoid it if you're allergic.")
        else:
            lines.append(f"{label.title()}: not listed. That does NOT confirm the dish is {label}-free.")
    lines.append("Not in our data: the full ingredient list, cooking oils and cross-contamination. I can't verify any "
                 "of these, so please confirm with the restaurant before ordering if you have an allergy.")
    if re.search(r"two|2 people|enough|sufficient|serve|portion|people", text):
        low = min(d.price for d, _ in rows)
        lines.append("Portion size isn't recorded, so I can't say whether one is enough for two. Two of the "
                     f"lowest-priced entry would be ₹{2 * low}" + (f" plus ₹{delivery} delivery." if delivery else "."))
    lines.append("I haven't added anything to your cart or placed an order.")
    return "\n".join(lines)

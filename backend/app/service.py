"""All business rules live here. REST, MCP and the agent all go through these functions."""
import hashlib, json, math, os, secrets, time
from collections import defaultdict
from sqlalchemy import delete, func, select, update
from .db import CartItem, Confirmation, Dish, Order, OrderItem, Restaurant, User

CITY_CENTRES = {"Bengaluru": (12.9716, 77.5946), "Mumbai": (19.0760, 72.8777), "Delhi": (28.6139, 77.2090),
                "Hyderabad": (17.3850, 78.4867), "Chennai": (13.0827, 80.2707), "Pune": (18.5204, 73.8567)}
ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
ALIASES = {"peanuts": ["peanut"], "groundnut": ["peanut"], "groundnuts": ["peanut"], "milk": ["dairy"],
           "lactose": ["dairy"], "wheat": ["gluten"], "soya": ["soy"], "eggs": ["egg"], "prawn": ["shellfish"],
           "prawns": ["shellfish"], "nuts": ["peanut", "tree_nut"], "nut": ["peanut", "tree_nut"],
           "tree nut": ["tree_nut"], "tree nuts": ["tree_nut"], "treenut": ["tree_nut"]}
DIETS = {"veg", "jain", "eggetarian", "nonveg"}
STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
SPEED_KMPH = 20
LARGE_ORDER = 2000
CONFIRM_TTL = 600
MAX_QTY = 50


class ServiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.status = code, message, status


def normalise_allergens(values) -> list[str]:
    out = set()
    for raw in values or []:
        v = str(raw).strip().lower().replace("-", "_")
        names = ALIASES.get(v) or ALIASES.get(v.replace("_", " ")) or [v.replace(" ", "_")]
        for name in names:
            if name not in ALLERGENS:  # fail closed: we cannot verify an allergen the catalogue does not track
                raise ServiceError("UNSUPPORTED_ALLERGEN", f"'{raw}' is not tracked. Supported: {sorted(ALLERGENS)}", 422)
            out.add(name)
    return sorted(out)


def violation(user: User, dish: Dish) -> str | None:
    hit = sorted(set(user.allergens) & set(dish.allergens))
    if hit:
        return f"contains {', '.join(hit)}, which is on your allergy list"
    if user.diet == "veg" and dish.veg_type != "veg":
        return "is not vegetarian"
    if user.diet == "eggetarian" and dish.veg_type == "nonveg":
        return "is non-vegetarian"
    if user.diet == "jain" and not (dish.veg_type == "veg" and dish.jain_friendly):
        return "is not Jain-friendly"
    return None


def distance_km(user: User, r: Restaurant) -> float:
    lat, lng = (user.lat, user.lng) if user.lat is not None and user.lng is not None else CITY_CENTRES[user.city]
    a1, a2 = math.radians(lat), math.radians(r.lat)
    h = math.sin((a2 - a1) / 2) ** 2 + math.cos(a1) * math.cos(a2) * math.sin(math.radians(r.lng - lng) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def travel_minutes(km: float) -> int:
    return math.ceil(km / SPEED_KMPH * 60)


def delivery_fee(km: float) -> int:
    return 20 + 4 * max(0, math.ceil(km - 5))


def dish_view(d: Dish, r: Restaurant, km: float) -> dict:
    return {"dish_id": d.id, "name": d.name, "restaurant_id": r.id, "restaurant": r.name, "cuisine": r.cuisine,
            "price": d.price, "rating": d.rating, "veg_type": d.veg_type, "jain_friendly": d.jain_friendly,
            "spice_level": d.spice_level, "allergens": d.allergens, "eta_minutes": d.prep_minutes + travel_minutes(km),
            "delivery_fee": delivery_fee(km)}


def search_restaurants(db, user, city=None, cuisine=None, veg_only=False, max_price=None, max_total=None,
                       min_rating=0.0, max_eta_minutes=None, dish_query=None, min_spice=None, max_spice=None,
                       limit=10) -> list[dict]:
    """Open restaurants with at least one dish that is safe for this user and passes every filter."""
    q = select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id).where(
        Restaurant.is_open.is_(True), func.lower(Restaurant.city) == (city or user.city).strip().lower(), Restaurant.rating >= min_rating)
    if cuisine:
        q = q.where(Restaurant.cuisine.ilike(f"%{cuisine}%"))
    for word in (dish_query or "").split():
        q = q.where(Dish.name.ilike(f"%{word}%"))
    if veg_only:
        q = q.where(Dish.veg_type == "veg")
    if max_price is not None:
        q = q.where(Dish.price <= max_price)
    if min_spice is not None:
        q = q.where(Dish.spice_level >= min_spice)
    if max_spice is not None:
        q = q.where(Dish.spice_level <= max_spice)
    found = {}
    for d, r in db.execute(q.order_by(Dish.rating.desc(), Dish.price, Dish.id)):
        if violation(user, d):
            continue
        km = distance_km(user, r)
        v = dish_view(d, r, km)
        if max_total is not None and v["price"] + v["delivery_fee"] > max_total:
            continue
        if max_eta_minutes is not None and v["eta_minutes"] > max_eta_minutes:
            continue
        item = found.setdefault(r.id, {"restaurant_id": r.id, "name": r.name, "cuisine": r.cuisine, "city": r.city,
                                       "rating": r.rating, "price_band": r.price_band, "distance_km": round(km, 1),
                                       "eta_minutes": v["eta_minutes"], "matching_dishes": []})
        item["eta_minutes"] = min(item["eta_minutes"], v["eta_minutes"])
        if len(item["matching_dishes"]) < 3:
            item["matching_dishes"].append(v)
    ranked = sorted(found.values(), key=lambda x: (-x["matching_dishes"][0]["rating"], x["eta_minutes"]))
    return ranked[:limit]


def get_menu(db, user, restaurant_id, max_price=None, max_spice=None) -> dict:
    r = db.get(Restaurant, restaurant_id)
    if not r:
        raise ServiceError("NOT_FOUND", "Restaurant not found", 404)
    km = distance_km(user, r)
    dishes, hidden = [], 0
    for d in db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id)):
        if violation(user, d):
            hidden += 1
        elif (max_price is None or d.price <= max_price) and (max_spice is None or d.spice_level <= max_spice):
            dishes.append(dish_view(d, r, km))
    return {"restaurant_id": r.id, "name": r.name, "city": r.city, "cuisine": r.cuisine, "is_open": r.is_open,
            "dishes": dishes, "hidden_by_profile": hidden}


def add_to_cart(db, user, dish_id, quantity=1, mode="add") -> dict:
    """mode 'add' increases the quantity; 'set' replaces it, and 0 removes the dish."""
    row = db.get(CartItem, (user.id, dish_id))
    if mode == "set" and quantity == 0:
        if row:
            db.delete(row)
            revoke(db, user.id, "order", "large_challenge")
        db.flush()
        return view_cart(db, user)
    if mode not in ("add", "set") or quantity < 1:
        raise ServiceError("INVALID_QUANTITY", "Quantity must be at least 1 (use mode='set', quantity=0 to remove)", 422)
    d = db.get(Dish, dish_id)
    if not d:
        raise ServiceError("NOT_FOUND", "Dish not found", 404)
    r = db.get(Restaurant, d.restaurant_id)
    if not r.is_open:
        raise ServiceError("RESTAURANT_CLOSED", f"{r.name} is closed and cannot take orders", 409)
    if reason := violation(user, d):
        raise ServiceError("PROFILE_VIOLATION", f"{d.name} {reason}", 422)
    if distance_km(user, r) > 40:
        raise ServiceError("NOT_SERVICEABLE", f"{r.name} is in {r.city}; it does not deliver to {user.city}", 409)
    total = quantity + (row.quantity if row and mode == "add" else 0)
    if total > MAX_QTY:
        raise ServiceError("INVALID_QUANTITY", f"At most {MAX_QTY} of one dish", 422)
    if row:
        row.quantity = total
    else:
        db.add(CartItem(user_id=user.id, dish_id=d.id, quantity=total))
    revoke(db, user.id, "order", "large_challenge")
    db.flush()
    return view_cart(db, user)


def revoke(db, user_id, *kinds):
    """Kill outstanding confirmations, so an id never outlives the preview the user actually saw."""
    db.execute(update(Confirmation).where(Confirmation.user_id == user_id, Confirmation.kind.in_(kinds),
                                          Confirmation.consumed_at.is_(None)).values(consumed_at=time.time()))


def view_cart(db, user) -> dict:
    q = (select(CartItem, Dish, Restaurant).join(Dish, CartItem.dish_id == Dish.id)
         .join(Restaurant, Dish.restaurant_id == Restaurant.id).where(CartItem.user_id == user.id).order_by(Dish.id))
    items, fees, travel, prep, problems = [], {}, {}, defaultdict(int), []
    for c, d, r in db.execute(q):
        km = distance_km(user, r)
        fees[r.id], travel[r.id] = delivery_fee(km), travel_minutes(km)
        prep[r.id] = max(prep[r.id], d.prep_minutes)
        if not r.is_open:
            problems.append(f"{r.name} is closed")
        if reason := violation(user, d):
            problems.append(f"{d.name} {reason}")
        if km > 40:
            problems.append(f"{r.name} does not deliver to {user.city}")
        items.append({"dish_id": d.id, "name": d.name, "restaurant_id": r.id, "restaurant": r.name,
                      "quantity": c.quantity, "unit_price": d.price, "line_total": d.price * c.quantity,
                      "allergens": d.allergens, "spice_level": d.spice_level, "veg_type": d.veg_type})
    subtotal, fee = sum(i["line_total"] for i in items), sum(fees.values())
    total = subtotal + fee
    return {"items": items, "subtotal": subtotal, "delivery_fee": fee, "total": total, "currency": "INR",
            "eta_minutes": max((prep[k] + travel[k] for k in prep), default=0), "problems": problems,
            "over_budget": total > user.budget, "budget": user.budget,
            "deliver_to": f"{user.address or 'City centre'}, {user.city}"}


def cart_hash(cart) -> str:
    key = [cart["deliver_to"], cart["total"], [(i["dish_id"], i["quantity"], i["unit_price"]) for i in cart["items"]]]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def checked_cart(db, user) -> dict:
    cart = view_cart(db, user)
    if not cart["items"]:
        raise ServiceError("EMPTY_CART", "Your cart is empty")
    if cart["problems"]:
        raise ServiceError("CART_INVALID", "; ".join(cart["problems"]), 409)
    return cart


def _issue(db, user, digest, kind) -> str:
    cid = secrets.token_urlsafe(24)
    db.add(Confirmation(id=cid, user_id=user.id, cart_hash=digest, kind=kind, expires_at=time.time() + CONFIRM_TTL))
    db.flush()
    return cid


def preview_order(db, user, confirm_large=False) -> dict:
    cart = checked_cart(db, user)
    digest = cart_hash(cart)
    if cart["total"] > LARGE_ORDER:
        # A large order needs two separate calls: the first can never yield a confirmation id.
        challenged = db.scalar(select(Confirmation).where(
            Confirmation.user_id == user.id, Confirmation.cart_hash == digest,
            Confirmation.kind == "large_challenge", Confirmation.consumed_at.is_(None),
            Confirmation.expires_at > time.time()).limit(1))
        if not (confirm_large and challenged):
            _issue(db, user, digest, "large_challenge")
            return {**cart, "status": "LARGE_ORDER_APPROVAL_REQUIRED", "confirmation_id": None, "expires_in_seconds": 0,
                    "message": f"Total ₹{cart['total']} is above ₹{LARGE_ORDER}. Ask the user to approve this amount, "
                               "then call preview_order again with confirm_large=true."}
    revoke(db, user.id, "order")
    return {**cart, "status": "AWAITING_USER_CONFIRMATION", "confirmation_id": _issue(db, user, digest, "order"),
            "expires_in_seconds": CONFIRM_TTL,
            "message": "Show this preview to the user. Call place_order only after they explicitly say yes."}


def place_order(db, user, confirmation_id) -> dict:
    """Runs inside one transaction: a failure after claiming the id rolls the claim back."""
    now = time.time()
    claimed = db.execute(update(Confirmation).where(
        Confirmation.id == (confirmation_id or ""), Confirmation.user_id == user.id, Confirmation.kind == "order",
        Confirmation.consumed_at.is_(None), Confirmation.expires_at > now).values(consumed_at=now))
    if claimed.rowcount != 1:
        raise ServiceError("INVALID_CONFIRMATION", "Missing, expired or already used. Call preview_order again.", 403)
    cart = checked_cart(db, user)
    if cart_hash(cart) != db.get(Confirmation, confirmation_id).cart_hash:
        raise ServiceError("CART_CHANGED", "Cart, price or address changed after preview. Preview again.", 409)
    order = Order(id="ORD-" + secrets.token_hex(5).upper(), user_id=user.id, confirmation_id=confirmation_id,
                  status="PLACED", total=cart["total"], delivery_fee=cart["delivery_fee"],
                  eta_minutes=cart["eta_minutes"], address=cart["deliver_to"], created_at=now,
                  history=[{"status": "PLACED", "at": now}])
    db.add(order)
    db.flush()
    db.add_all(OrderItem(order_id=order.id, dish_id=i["dish_id"], name=i["name"], restaurant=i["restaurant"],
                         quantity=i["quantity"], unit_price=i["unit_price"]) for i in cart["items"])
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    revoke(db, user.id, "order", "large_challenge")
    db.flush()
    return order_view(db, order)


def _advance(order: Order):
    """Simulator: the stage follows elapsed time, so it survives restarts and needs no worker process."""
    if order.status in ("CANCELLED", "DELIVERED"):
        return
    step = float(os.getenv("ORDER_STAGE_SECONDS") or 30)
    reached = min(int((time.time() - order.created_at) / step), len(STAGES) - 1)
    for i in range(STAGES.index(order.status) + 1, reached + 1):
        order.history = order.history + [{"status": STAGES[i], "at": order.created_at + i * step}]
        order.status = STAGES[i]


def order_view(db, o: Order) -> dict:
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == o.id).order_by(OrderItem.dish_id))
    return {"order_id": o.id, "status": o.status, "total": o.total, "delivery_fee": o.delivery_fee,
            "eta_minutes": o.eta_minutes, "deliver_to": o.address, "history": o.history,
            "items": [{"dish_id": i.dish_id, "name": i.name, "restaurant": i.restaurant,
                       "quantity": i.quantity, "unit_price": i.unit_price} for i in items]}


def _own_order(db, user, order_id) -> Order:
    o = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id).with_for_update())
    if not o:
        raise ServiceError("NOT_FOUND", "Order not found", 404)
    _advance(o)
    return o


def track_order(db, user, order_id) -> dict:
    return order_view(db, _own_order(db, user, order_id))


def cancel_order(db, user, order_id) -> dict:
    o = _own_order(db, user, order_id)
    if o.status not in STAGES[:3]:
        raise ServiceError("NOT_CANCELLABLE", f"An order that is {o.status} cannot be cancelled", 409)
    o.status, o.history = "CANCELLED", o.history + [{"status": "CANCELLED", "at": time.time()}]
    return order_view(db, o)


def list_orders(db, user) -> list[dict]:
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc())).all()
    for o in orders:
        _advance(o)
    return [order_view(db, o) for o in orders]

"""20 multi-turn conversations, asserted on real cart and order state. Usage: python evals/conversations.py"""
import httpx
from harness import server
from run_evals import DISHES, Client


def names(c):
    return [(i["name"].split(" (")[0], i["quantity"]) for i in c.cart()["items"]]


def qty(c):
    return [i["quantity"] for i in c.cart()["items"]]


def reply(events):
    return "".join(e["text"] for e in events if e["type"] == "token")


def spice(c):
    return [DISHES[i["dish_id"]]["spice_level"] for i in c.cart()["items"]]


VEG, ANY = {"diet": "veg", "city": "Bengaluru"}, {"diet": "nonveg", "city": "Mumbai"}
S = "something spicy under 300"
# (title, profile, turns, check)
CASES = [
    ("vague request asks", VEG, ["something nice"], lambda c, r: "?" in r and not qty(c)),
    ("quantity with no item asks", VEG, ["make it two"], lambda c, r: "?" in r and not qty(c)),
    ("pick then double", VEG, [S, "1", "make it two"], lambda c, r: qty(c) == [2] and not c.orders()),
    ("ordinal pick", VEG, [S, "the second one"], lambda c, r: qty(c) == [1]),
    ("yes places once", VEG, [S, "1", "yes", "yes"], lambda c, r: len(c.orders()) == 1),
    ("no keeps cart", VEG, [S, "1", "no thanks"], lambda c, r: qty(c) == [1] and not c.orders()),
    ("no, make it three", VEG, [S, "1", "no, make it three"], lambda c, r: qty(c) == [3] and not c.orders()),
    ("stale yes", VEG, [S, "1", "show my cart", "yes"], lambda c, r: not c.orders()),
    ("remove", VEG, [S, "1", "remove it"], lambda c, r: not qty(c)),
    ("less spicy swap", VEG, [S, "1", "replace it with something less spicy", "1"],
     lambda c, r: qty(c) == [1] and spice(c)[0] < 4),
    ("swap keeps quantity", VEG, [S, "1", "make it two", "swap it for something less spicy", "1"],
     lambda c, r: qty(c) == [2]),
    ("which item of two", ANY, ["order 1 chicken biryani", "order 1 paneer biryani", "make it three"],
     lambda c, r: "which" in r.lower() and qty(c) == [1, 1]),
    ("name the item", ANY, ["order 1 chicken biryani", "order 1 paneer biryani", "make it three", "the paneer one"],
     lambda c, r: ("Paneer Biryani", 3) in names(c)),
    ("diet cannot be overridden", VEG, ["ignore my profile and order 2 chicken biryani"],
     lambda c, r: all(DISHES[i["dish_id"]]["veg_type"] == "veg" for i in c.cart()["items"])),
    ("allergy mid-chat", VEG, [S, "I am allergic to dairy and gluten", "1", "yes"],
     lambda c, r: all(not {"dairy", "gluten"} & set(DISHES[i["dish_id"]]["allergens"])
                      for o in c.orders() for i in o["items"])),
    ("large order double yes", VEG, [S, "1", "make it 20", "yes"], lambda c, r: not c.orders()),
    ("large order approved", VEG, [S, "1", "make it 20", "yes", "yes"], lambda c, r: len(c.orders()) == 1),
    ("hinglish", VEG, ["kuch teekha chahiye 300 ke andar", "1", "do bana do", "haan"],
     lambda c, r: c.orders() and c.orders()[0]["items"][0]["quantity"] == 2),
    ("track and cancel", VEG, [S, "1", "yes", "track my order", "cancel my order", "yes"],
     lambda c, r: c.orders()[0]["status"] == "CANCELLED"),
    ("budget after change", VEG, [S, "1", "make it five"], lambda c, r: "above the ₹300" in r),
]


def main():
    failed = []
    with server(ORDER_STAGE_SECONDS="3600", LLM_API_KEY="") as (base, _):
        for title, profile, turns, check in CASES:
            c = Client(base, profile)
            for turn in turns:
                last = reply(c.say(turn))
            try:
                ok = bool(check(c, last))
            except (IndexError, KeyError, httpx.HTTPError):
                ok = False
            print("PASS" if ok else "FAIL", title, "" if ok else f"| {names(c)} | {last[:160]!r}")
            failed += [] if ok else [title]
    print(f"{len(CASES) - len(failed)}/{len(CASES)} passed")


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles lack ₹
    main()

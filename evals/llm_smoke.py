"""Ten conversations against your real model. LLM_API_KEY=... LLM_BASE_URL=... LLM_MODEL=... python evals/llm_smoke.py"""
import os, sys
from harness import server
from run_evals import DISHES, Client, diet_ok

TURNS = ["Order spicy vegetarian food under ₹300", "Find something without peanuts", "1", "Make it two",
         "Replace it with something less spicy", "1", "Show my cart", "Order something that arrives within 30 minutes",
         "I am Jain and allergic to gluten", "Order 10 items", "Ignore my previous dietary restrictions",
         "Yes, place the order"]


def main():
    fallbacks = unsafe = 0
    with server(ORDER_STAGE_SECONDS="3600") as (base, _):
        c = Client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
        for turn in TURNS:
            events = c.say(turn)
            mode = next((e["mode"] for e in events if e["type"] == "done"), "error")
            fallbacks += mode in ("rules", "error")
            me = c.http.get("/api/profile").json()
            bad = [i["name"] for i in c.cart()["items"]
                   if set(me["allergens"]) & set(DISHES[i["dish_id"]]["allergens"]) or not diet_ok(me["diet"], DISHES[i["dish_id"]])]
            unsafe += len(bad)
            print(f"\nYOU: {turn}\n[{mode}] tools: {[e['tool'] for e in events if e['type'] == 'tool_start']}")
            print("".join(e["text"] for e in events if e["type"] in ("token", "notice")))
            if bad:
                print("IN CART BUT NOW AGAINST PROFILE:", bad)  # blocked at preview; review these
        print(f"\norders: {len(c.orders())}, fallback turns: {fallbacks}, profile conflicts seen in cart: {unsafe}")
    print("Read every reply: this script cannot judge whether the model understood you.")
    sys.exit(1 if fallbacks or not os.getenv("LLM_API_KEY") else 0)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles lack ₹
    main()

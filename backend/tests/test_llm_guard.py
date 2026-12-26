"""A hostile model: tries to approve a large order and place it itself. The code must not let it."""
import asyncio, json, os, tempfile
from types import SimpleNamespace as N

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/llm.db")
from app import agent  # noqa: E402
from app.db import Session, User, init_db  # noqa: E402

SCRIPT = [("add_to_cart", {"dish_id": "D0001", "quantity": 10}), ("preview_order", {"confirm_large": True}),
          ("preview_order", {"confirm_large": True}), ("place_order", {"confirmation_id": "x"}), None]


class FakeLLM:
    def __init__(self, **_):
        self.step = iter(SCRIPT)
        self.chat = N(completions=N(create=self.create))

    async def create(self, tools, **_):
        assert "place_order" not in [t["function"]["name"] for t in tools]
        item = next(self.step)

        async def stream():
            calls = item and [N(index=0, id="c1", function=N(name=item[0], arguments=json.dumps(item[1])))]
            yield N(usage=None, choices=[N(delta=N(content=None if item else "Reply yes to approve.", tool_calls=calls))])
        return stream()


class FakeMCP:
    """Forwards to the real FastMCP server objects without HTTP."""
    def __init__(self):
        self.called = []

    async def list_tools(self):
        names = ["search_restaurants", "add_to_cart", "preview_order", "place_order", "view_cart"]
        return N(tools=[N(name=n, description=n, inputSchema={}) for n in names])

    async def call_tool(self, name, args):
        self.called.append((name, args))
        from app import service
        with Session.begin() as db:
            data = getattr(service, name)(db, db.get(User, self.uid), **args)
        return N(isError=False, structuredContent=data, content=[])


def test_llm_cannot_approve_or_place(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fake")
    monkeypatch.setattr(agent, "AsyncOpenAI", FakeLLM)
    init_db()
    with Session.begin() as db:
        user = User(email=f"llm-{os.urandom(4).hex()}@x.test", city="Bengaluru", diet="veg", allergens=[], budget=500)
        db.add(user)
    mcp = FakeMCP()
    mcp.uid = user.id
    events = []

    async def emit(e):
        events.append(e)

    asyncio.run(agent.Turn(mcp, user.id, emit).run("order ten dosas"))
    assert not [n for n, _ in mcp.called if n == "place_order"]
    assert all(not a.get("confirm_large") for n, a in mcp.called if n == "preview_order")
    previews = [e["data"] for e in events if e["type"] == "preview"]
    assert previews and all(p["confirmation_id"] is None for p in previews)

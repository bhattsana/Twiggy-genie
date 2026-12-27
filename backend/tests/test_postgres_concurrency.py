import asyncio, os, sys
from pathlib import Path
import httpx, pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
from harness import server
from harness import validate_test_database_url


requires_postgres = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL is not configured; real PostgreSQL integration test not run",
)


def test_test_database_url_must_be_local_and_isolated():
    validate_test_database_url("postgresql+psycopg://twiggy_test:test-only@localhost:55432/twiggy_test")
    with pytest.raises(ValueError):
        validate_test_database_url("postgresql+psycopg://user:secret@prod.example.com/orders")
    with pytest.raises(ValueError):
        validate_test_database_url("postgresql+psycopg://twiggy_test:test-only@localhost:55432/production")


@requires_postgres
def test_postgres_concurrent_cart_and_replay():
    extra = {"DATABASE_URL": os.environ["TEST_DATABASE_URL"], "LLM_API_KEY": ""}
    with server(**extra) as (base, _):
        asyncio.run(run_postgres_scenario(base))


async def run_postgres_scenario(base):
    async with httpx.AsyncClient(base_url=base, timeout=30) as client:
        token = (await client.post("/api/eval/token", json={"city": "Bengaluru"})).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        adds = await asyncio.gather(*[
            client.post("/api/cart/items", headers=headers,
                        json={"dish_id": "D0001", "quantity": 1, "mode": "add"})
            for _ in range(12)
        ])
        assert all(r.status_code == 200 for r in adds)
        cart = (await client.get("/api/cart", headers=headers)).json()
        assert cart["items"][0]["quantity"] == 12

        preview = (await client.post("/api/orders/preview", headers=headers,
                                     json={})).json()
        if preview["status"] == "LARGE_ORDER_APPROVAL_REQUIRED":
            preview = (await client.post("/api/orders/preview", headers=headers,
                                         json={"confirm_large": True})).json()
        assert preview["status"] == "AWAITING_USER_CONFIRMATION", preview
        cid = preview["confirmation_id"]
        assert cid
        places = await asyncio.gather(*[
            client.post("/api/orders/place", headers=headers,
                        json={"confirmation_id": cid, "explicit_confirmation": True})
            for _ in range(2)
        ], return_exceptions=True)
        exceptions = [r for r in places if isinstance(r, BaseException)]
        assert not exceptions, f"Concurrent place requests raised exceptions: {exceptions}"
        responses = [r for r in places if not isinstance(r, BaseException)]
        assert len(responses) == 2
        successes = [r for r in responses if r.status_code == 200]
        failures = [r for r in responses if r.status_code != 200]
        assert len(successes) == 1
        assert len(failures) == 1
        assert failures[0].status_code == 403, failures[0].text
        assert failures[0].json()["error"] == "INVALID_CONFIRMATION"

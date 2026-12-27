import asyncio, json, logging, os, secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from . import service
from .agent import Turn, mcp_session
from .auth import check_password, hash_password, make_token, user_id_from_header
from .db import Conversation, Session, User, init_db
from .mcp_server import build_mcp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
City = Literal["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


class Profile(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = []
    city: City = "Bengaluru"
    budget: int = Field(500, ge=1, le=100000)
    address: str = Field("", max_length=300)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=128)


class Signup(Credentials, Profile):
    pass


class CartIn(BaseModel):
    dish_id: str
    quantity: int = Field(1, ge=0, le=50)
    mode: Literal["add", "set"] = "add"


class PreviewIn(BaseModel):
    confirm_large: bool = False


class PlaceIn(BaseModel):
    confirmation_id: str
    explicit_confirmation: Literal[True]


class CancelIn(BaseModel):
    confirmation_id: str
    explicit_confirmation: Literal[True]


class SharedCartJoin(BaseModel):
    invite_code: str = Field(min_length=20, max_length=200)


class SharedCartItemIn(BaseModel):
    dish_id: str = Field(min_length=1, max_length=100)
    quantity: int = Field(1, ge=0, le=50)
    mode: Literal["add", "set"] = "add"


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


def public(u: User) -> dict:
    return {k: getattr(u, k) for k in ("id", "email", "city", "diet", "allergens", "unknown_allergens",
                                       "budget", "address", "lat", "lng")}


def create_app() -> FastAPI:
    init_db()
    mcp = build_mcp()
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(_):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Twiggy Genie API", version="2.0", lifespan=lifespan)

    @app.middleware("http")
    async def require_mcp_token(request, call_next):
        if request.url.path.rstrip("/") == "/mcp" and request.method != "OPTIONS":
            if await asyncio.to_thread(user_id_from_header, request.headers.get("authorization")) is None:
                return JSONResponse({"error": "UNAUTHORIZED", "message": "Bearer token required"}, 401,
                                    {"WWW-Authenticate": "Bearer"})
        return await call_next(request)

    app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
                       allow_methods=["*"], allow_headers=["*"], expose_headers=["mcp-session-id"])

    @app.exception_handler(service.ServiceError)
    async def service_error(_, e):
        return JSONResponse({"error": e.code, "detail": e.message}, e.status)

    def db_session():
        with Session.begin() as db:
            yield db

    def current_user(authorization: str | None = Header(None), db=Depends(db_session, scope="function")):
        uid = user_id_from_header(authorization)
        if uid is None:
            raise HTTPException(401, "Invalid or missing token")
        return db, db.get(User, uid)

    Auth = Depends(current_user, scope="function")

    def new_user(db, p: Profile, email: str, password_hash: str = "") -> User:
        data = p.model_dump(exclude={"email", "password"})
        data["allergens"] = service.normalise_allergens(data["allergens"])
        user = User(email=email, password_hash=password_hash, **data)
        db.add(user)
        db.commit()
        return user

    # public demo login for reviewers (listed in the README); it holds no real data
    with Session() as db:
        if not db.scalar(select(User).where(User.email == "demo@twiggy.example")):
            new_user(db, Profile(), "demo@twiggy.example", hash_password("TwiggyDemo123"))

    @app.get("/health")
    def health():
        return {"status": "ok", "planner": "llm" if os.getenv("LLM_API_KEY") else "rules"}

    @app.post("/api/eval/token")
    def eval_token(p: Profile):
        with Session() as db:
            return {"token": make_token(new_user(db, p, f"eval-{secrets.token_hex(8)}@eval.invalid").id)}

    @app.post("/api/auth/signup", status_code=201)
    def signup(body: Signup):
        with Session() as db:
            email = body.email.lower()
            if db.scalar(select(User).where(User.email == email)):
                raise HTTPException(409, "Email already registered")
            u = new_user(db, body, email, hash_password(body.password))
            return {"token": make_token(u.id), "user": public(u)}

    @app.post("/api/auth/login")
    def login(body: Credentials):
        with Session() as db:
            u = db.scalar(select(User).where(User.email == body.email.lower()))
            if not u or not check_password(body.password, u.password_hash):
                raise HTTPException(401, "Incorrect email or password")
            return {"token": make_token(u.id), "user": public(u)}

    @app.get("/api/profile")
    def profile(auth=Auth):
        return public(auth[1])

    @app.put("/api/profile")
    def update_profile(body: Profile, auth=Auth):
        db, user = auth
        user = service.lock_user(db, user.id, user)
        data = body.model_dump()
        data["allergens"] = service.normalise_allergens(data["allergens"])
        if data["city"] != user.city:
            data["lat"] = data["lng"] = None
        for key, value in data.items():
            setattr(user, key, value)
        service.revoke(db, user.id, "order", "large_challenge")
        return public(user)

    @app.post("/api/group-carts", status_code=201)
    def create_group_cart(auth=Auth):
        return service.create_shared_cart(*auth)

    @app.post("/api/group-carts/join")
    def join_group_cart(body: SharedCartJoin, auth=Auth):
        return service.join_shared_cart(*auth, body.invite_code)

    @app.get("/api/group-carts/{cart_id}")
    def read_group_cart(cart_id: str, auth=Auth):
        return service.read_shared_cart(*auth, cart_id)

    @app.post("/api/group-carts/{cart_id}/items")
    def update_group_cart_item(cart_id: str, body: SharedCartItemIn, auth=Auth):
        return service.update_shared_cart_item(*auth, cart_id, body.dish_id, body.quantity, body.mode)

    @app.delete("/api/group-carts/{cart_id}/members/me")
    def leave_group_cart(cart_id: str, auth=Auth):
        return service.leave_shared_cart(*auth, cart_id)

    @app.post("/api/group-carts/{cart_id}/transfer")
    def transfer_group_cart(cart_id: str, auth=Auth):
        return service.transfer_shared_cart(*auth, cart_id)

    @app.get("/api/restaurants")
    def restaurants(cuisine: str | None = None, veg_only: bool = False, max_price: int | None = None,
                    min_rating: float = 0, max_eta_minutes: int | None = None, dish_query: str | None = None,
                    exclude_categories: list[Literal["desserts", "snacks"]] | None = None,
                    course: Literal["main"] | None = None, max_total: int | None = None, auth=Auth):
        return service.search_restaurants(*auth, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
                                          min_rating=min_rating, max_eta_minutes=max_eta_minutes,
                                          dish_query=dish_query, exclude_categories=exclude_categories,
                                          course=course, max_total=max_total, limit=20)

    @app.get("/api/restaurants/{restaurant_id}/menu")
    def menu(restaurant_id: str, max_price: int | None = None, max_spice: int | None = None, auth=Auth):
        return service.get_menu(*auth, restaurant_id, max_price, max_spice)

    @app.get("/api/cart")
    def cart(auth=Auth):
        return service.view_cart(*auth)

    @app.post("/api/cart/items")
    def cart_item(body: CartIn, auth=Auth):
        return service.add_to_cart(*auth, body.dish_id, body.quantity, body.mode)

    @app.post("/api/orders/preview")
    def preview(body: PreviewIn, auth=Auth):
        return service.preview_order(*auth, body.confirm_large)

    @app.post("/api/orders/place")
    def place(body: PlaceIn, auth=Auth):
        return service.place_order(*auth, body.confirmation_id, body.explicit_confirmation)

    @app.get("/api/orders")
    def orders(auth=Auth):
        return service.list_orders(*auth)

    @app.get("/api/orders/{order_id}")
    def track(order_id: str, auth=Auth):
        return service.track_order(*auth, order_id)

    @app.post("/api/orders/{order_id}/cancel")
    def cancel(order_id: str, body: CancelIn, auth=Auth):
        return service.cancel_order(*auth, order_id, body.explicit_confirmation, body.confirmation_id)

    @app.post("/api/orders/{order_id}/cancel/preview")
    def cancel_preview(order_id: str, auth=Auth):
        return service.preview_cancellation(*auth, order_id)

    @app.get("/api/orders/{order_id}/events")
    async def events(order_id: str, authorization: str | None = Header(None)):
        uid = await asyncio.to_thread(user_id_from_header, authorization)
        if uid is None:
            raise HTTPException(401, "Invalid or missing token")

        def read():
            with Session.begin() as db:
                return service.track_order(db, db.get(User, uid), order_id)

        first = await asyncio.to_thread(read)  # raises 404 before the stream starts

        async def stream():
            order, last = first, None
            while True:
                if order["status"] != last:
                    last = order["status"]
                    yield f"data: {json.dumps(order)}\n\n"
                if last in ("DELIVERED", "CANCELLED"):
                    return
                await asyncio.sleep(2)
                order = await asyncio.to_thread(read)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.get("/api/chat/history")
    def history(auth=Auth):
        convo = auth[0].get(Conversation, auth[1].id)
        return convo.messages if convo else []

    @app.delete("/api/chat/history")
    def clear_history(auth=Auth):
        if convo := auth[0].get(Conversation, auth[1].id):
            auth[0].delete(convo)
        return []

    @app.post("/api/chat")
    async def chat(body: ChatIn, authorization: str | None = Header(None)):
        uid = await asyncio.to_thread(user_id_from_header, authorization)
        if uid is None:
            raise HTTPException(401, "Invalid or missing token")
        token, queue = authorization.split(" ", 1)[1], asyncio.Queue()

        async def work():
            try:
                async with mcp_session(token) as session:
                    await Turn(session, uid, queue.put).run(body.message)
            except Exception:
                logging.exception("chat turn failed")
                await queue.put({"type": "error", "text": "Something went wrong. Please try again."})
            finally:
                await queue.put(None)

        async def stream():
            task = asyncio.create_task(work())
            while (event := await queue.get()) is not None:
                yield f"data: {json.dumps(event)}\n\n"
            await task

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    app.router.routes.extend(mcp_app.routes)  # serves /mcp
    dist = Path(os.getenv("FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist")).resolve()
    if dist.is_dir():
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404, "Not found")
            file = (dist / path).resolve()
            return FileResponse(file if file.is_relative_to(dist) and file.is_file() else dist / "index.html")
    return app


app = create_app()

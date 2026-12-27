import json, os, time
from pathlib import Path
from sqlalchemy import JSON, ForeignKey, create_engine, func, select
from sqlalchemy import inspect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

URL = os.getenv("DATABASE_URL") or "sqlite:///./twiggy.db"
if os.getenv("RENDER") and URL.startswith("sqlite"):
    raise RuntimeError("Set DATABASE_URL: SQLite on Render is erased on every restart")
for prefix in ("postgres://", "postgresql://"):
    if URL.startswith(prefix):
        URL = "postgresql+psycopg://" + URL[len(prefix):]
engine = create_engine(URL, pool_pre_ping=True,
                       connect_args={"check_same_thread": False, "timeout": 15} if URL.startswith("sqlite") else {})
Session = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    """Account plus profile (1:1, kept in one table)."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(default="")
    city: Mapped[str]
    diet: Mapped[str]
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    unknown_allergens: Mapped[list] = mapped_column(JSON, default=list)
    budget: Mapped[int] = mapped_column(default=500)
    address: Mapped[str] = mapped_column(default="")
    lat: Mapped[float | None]
    lng: Mapped[float | None]
    created_at: Mapped[float] = mapped_column(default=time.time)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str] = mapped_column(index=True)
    description: Mapped[str]  # untrusted text: never returned by any tool or endpoint
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list] = mapped_column(JSON)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]


class CartItem(Base):
    """A user's cart is the set of their rows, so there is no cart id to guess."""
    __tablename__ = "cart_items"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]


class Confirmation(Base):
    __tablename__ = "order_confirmations"
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    cart_hash: Mapped[str]
    kind: Mapped[str]  # "order" or "large_challenge"
    expires_at: Mapped[float]
    consumed_at: Mapped[float | None]


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    confirmation_id: Mapped[str] = mapped_column(unique=True)
    status: Mapped[str]
    total: Mapped[int]
    delivery_fee: Mapped[int]
    eta_minutes: Mapped[int]
    address: Mapped[str]
    created_at: Mapped[float]
    history: Mapped[list] = mapped_column(JSON)


class OrderItem(Base):
    __tablename__ = "order_items"
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str]
    restaurant: Mapped[str]
    quantity: Mapped[int]
    unit_price: Mapped[int]


class Conversation(Base):
    __tablename__ = "conversations"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    messages: Mapped[list] = mapped_column(JSON, default=list)


class SharedCart(Base):
    __tablename__ = "shared_carts"
    id: Mapped[str] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    invite_hash: Mapped[str] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(default="OPEN")
    created_at: Mapped[float] = mapped_column(default=time.time)


class SharedCartMember(Base):
    __tablename__ = "shared_cart_members"
    cart_id: Mapped[str] = mapped_column(ForeignKey("shared_carts.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)


class SharedCartItem(Base):
    __tablename__ = "shared_cart_items"
    cart_id: Mapped[str] = mapped_column(ForeignKey("shared_carts.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]


def init_db():
    """Create tables and seed the catalogue once. Dataset ids are kept as they are."""
    Base.metadata.create_all(engine)
    # Lightweight migration for databases created before unknown-allergy protection existed.
    with engine.begin() as conn:
        if URL.startswith("sqlite"):
            columns = {row[1] for row in conn.exec_driver_sql("pragma table_info(users)").all()}
            if "unknown_allergens" not in columns:
                conn.exec_driver_sql("alter table users add column unknown_allergens JSON")
        elif engine.dialect.name == "postgresql":
            columns = {column["name"] for column in inspect(conn).get_columns("users")}
            if "unknown_allergens" not in columns:
                conn.exec_driver_sql("alter table users add column unknown_allergens JSON")
    data = Path(__file__).resolve().parents[1] / "data"
    with Session.begin() as db:
        if not db.scalar(select(func.count()).select_from(Restaurant)):
            db.add_all(Restaurant(**r) for r in json.loads((data / "restaurants.json").read_text(encoding="utf-8")))
            db.flush()
            db.add_all(Dish(**d) for d in json.loads((data / "dishes.json").read_text(encoding="utf-8")))

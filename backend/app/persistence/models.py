from sqlalchemy import ForeignKey, ForeignKeyConstraint, Index, JSON, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class AccountRow(Base):
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    username: Mapped[str] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))


class LoginSessionRow(Base):
    __tablename__ = "login_sessions"
    __table_args__ = (Index("ix_login_sessions_expiry", "expires_at"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    expires_at: Mapped[int]


class RouteRow(Base):
    __tablename__ = "routes"
    __table_args__ = (Index("ix_routes_region", "region"),)

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    region: Mapped[str] = mapped_column(String(250))
    details: Mapped[dict] = mapped_column(JSON)
    nodes: Mapped[list["NodeRow"]] = relationship(
        cascade="all, delete-orphan", order_by="NodeRow.position", lazy="selectin"
    )
    segments: Mapped[list["SegmentRow"]] = relationship(
        cascade="all, delete-orphan", order_by="SegmentRow.position", lazy="selectin"
    )


class NodeRow(Base):
    __tablename__ = "route_nodes"

    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    details: Mapped[dict] = mapped_column(JSON)
    overnight: Mapped[list["OvernightRow"]] = relationship(
        cascade="all, delete-orphan", order_by="OvernightRow.position", lazy="selectin"
    )


class SegmentRow(Base):
    __tablename__ = "route_segments"

    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    details: Mapped[dict] = mapped_column(JSON)


class SegmentSearchRow(Base):
    __tablename__ = "route_segment_search"
    __table_args__ = (
        ForeignKeyConstraint(["route_id", "position"], ["route_segments.route_id", "route_segments.position"],
                             ondelete="CASCADE"),
    )

    route_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    metrics: Mapped[dict] = mapped_column(JSON)
    osm_nodes: Mapped[str | None] = mapped_column(Text)


class OvernightRow(Base):
    __tablename__ = "overnight_options"
    __table_args__ = (ForeignKeyConstraint(
        ["route_id", "node_position"], ["route_nodes.route_id", "route_nodes.position"], ondelete="CASCADE"
    ),)

    route_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    node_position: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    details: Mapped[dict] = mapped_column(JSON)


class ItineraryRow(Base):
    __tablename__ = "itineraries"
    __table_args__ = (
        Index("ix_itineraries_completed_route", "completed", "route_id"),
        Index("ix_itineraries_owner", "owner_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="RESTRICT"))
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    revision: Mapped[int] = mapped_column(default=1)
    completed: Mapped[bool] = mapped_column(default=False)
    route_snapshot: Mapped[dict] = mapped_column(JSON)
    plan: Mapped[dict] = mapped_column(JSON)
    __mapper_args__ = {"version_id_col": revision}


class RouteFeedbackRow(Base):
    __tablename__ = "route_feedback"
    __table_args__ = (Index("ix_route_feedback_active", "status", "valid_through"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    reporter_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    created_at: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16))
    details: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(default=1)
    valid_from: Mapped[str | None] = mapped_column(String(10))
    valid_through: Mapped[str | None] = mapped_column(String(10))
    __mapper_args__ = {"version_id_col": revision}

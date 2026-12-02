# ==================================================
# Device Maintenance Plan
#
# Which catalog task applies to one device, how often,
# and when it was last done.
#
# Examples:
#     Water Heater   Flush            every 12 months   last 2026-05-14
#     Honda Civic    Oil Change       every  6 months   last 2026-09-02
#     Furnace        Filter Change    every  3 months   last 2026-11-01
#
# What is NOT stored here:
#     The next due date. It is always
#     last_performed_on + interval_months, worked out
#     when the page is drawn. Storing it would mean a
#     second copy of the truth, and two numbers that
#     can drift apart.
#
# interval_months is copied from the catalog item when
# the plan is created, then owned by the plan. Change
# the catalog later and existing plans keep the interval
# they were set up with, which is what you want: a real
# water heater on an 18-month cycle should not silently
# become 12 because the catalog changed.
#
# last_performed_on is copied from the newest matching
# service record when the plan is created, then updated
# as new records are logged. It is a convenience copy:
# device_service_records stays the history of truth.
# ==================================================

from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    ForeignKey
)
from sqlalchemy.orm import relationship

from database import Base

# Imported for side-effect registration in the same
# metadata, so a flush that only knows about
# MaintenancePlan can still resolve the foreign keys.
from house.models.device_model import Device  # noqa: F401
from models import ServiceItem  # noqa: F401


class MaintenancePlan(Base):

    __tablename__ = "device_maintenance_plans"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    device_id = Column(
        Integer,
        ForeignKey("devices.id"),
        nullable=False,
        index=True
    )

    service_item_id = Column(
        Integer,
        ForeignKey("service_items.id"),
        nullable=False,
        index=True
    )

    interval_months = Column(
        Integer,
        nullable=False,
        default=12
    )

    last_performed_on = Column(
        String,
        nullable=True
    )

    notes = Column(
        String,
        nullable=True
    )

    archived = Column(
        Boolean,
        nullable=False,
        default=False
    )

    # Read-only convenience: plan.item.item_name, so a
    # page showing ten plans does not fire ten queries.
    item = relationship(
        "ServiceItem",
        lazy="joined"
    )

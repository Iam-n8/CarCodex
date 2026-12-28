# ==================================================
# Device Service Record
#
# One completed repair or service event on a device.
#
# Examples:
#     Water Heater   Flush tank      2019-08-14   $180
#     Furnace        Filter change   2026-03-02   $35
#     Garage Door    Spring replaced 2025-11-20   $310
#
# Why this is not a field on Device:
#     A device has one PURCHASE cost. It has many
#     REPAIR costs, one per event, forever. A single
#     "cost" column would flatten a history into one
#     number and lose the dates and vendors.
#
# service_item_name is a label, copied at the time of
# the record, not a foreign key. If the catalog is
# later renamed or retired, old invoices stay truthful.
# ==================================================

from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    ForeignKey
)

from database import Base

# Imported for side-effect registration in the same
# metadata, so a flush that only knows about
# ServiceRecord can still resolve device_id.
from house.models.device_model import Device  # noqa: F401



class ServiceRecord(Base):

    __tablename__ = "device_service_records"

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
    # Which catalog task this was, when it was one.
    # Nullable: an ad-hoc repair ("spring snapped")
    # belongs to no catalog item, and still must be
    # recordable.
    
    service_item_id = Column(
        Integer,
        ForeignKey("service_items.id"),
        nullable=True,
        index=True
    )

    # Copied from houses.id so a house-wide spend
    # report does not need to join through devices.
    house_id = Column(
        Integer,
        ForeignKey("houses.id"),
        nullable=False,
        index=True
    )

    performed_on = Column(
        String,
        nullable=False
    )

    service_item_name = Column(
        String,
        nullable=False,
        default=""
    )

    description = Column(
        String,
        nullable=True
    )

    vendor = Column(
        String,
        nullable=False,
        default=""
    )

    invoice_number = Column(
        String,
        nullable=False,
        default=""
    )

    # Float, not Integer: receipts have cents.
    cost = Column(
        Float,
        nullable=True
    )
    
    # The receipt or invoice this record came with
    # (documents.id). NULL when nothing was attached.
    document_id = Column(
        Integer,
        nullable=True
    )
    
    # One id per maintenance visit (Update 23).
    # Every record written by the same visit shares it,
    # so the visit can be edited or deleted as one unit.
    # NULL on older rows (migration 021 backfills them).
    visit_id = Column(
        Integer,
        nullable=True,
        index=True
    )

    notes = Column(
        String,
        nullable=True
    )

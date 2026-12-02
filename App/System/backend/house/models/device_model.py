# ==================================================
# Device
#
# One physical, serial-numbered thing in a house.
#
# Examples:
#     Water Heater   SN 8842-A   in Utility Room
#     Furnace        SN 4421-XP  in Utility Room
#     Smoke Detectors  qty 12    no serial
#
# The service catalog holds TYPES of work. A device is
# an INSTANCE of a thing. asset_type is the bridge:
# it matches ServiceItem.service_type_match, so
# choosing "water" on a device pulls in the water
# maintenance items automatically.
# ==================================================

from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    Float,
    ForeignKey
)

from database import Base

# Imported for its side effect: Place registers the
# places table in the same metadata, so a flush or
# create_all that only knows about Device can still
# resolve devices.place_id.
from house.models.place_model import Place  # noqa: F401


class Device(Base):

    __tablename__ = "devices"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    house_id = Column(
        Integer,
        ForeignKey("houses.id"),
        nullable=False,
        index=True
    )

    place_id = Column(
        Integer,
        ForeignKey("places.id"),
        nullable=True,
        index=True
    )

    name = Column(
        String,
        nullable=False
    )

    asset_type = Column(
        String,
        nullable=False,
        default=""
    )

    serial = Column(
        String,
        nullable=False,
        default=""
    )

    qty = Column(
        Integer,
        nullable=False,
        default=1
    )

    manufacturer = Column(
        String,
        nullable=False,
        default=""
    )

    model = Column(
        String,
        nullable=False,
        default=""
    )

    installed_on = Column(
        String,
        nullable=True
    )

    warranty_expiry = Column(
        String,
        nullable=True
    )

    # ----------------------------------------------
    # Purchase Cost
    #
    # What the thing cost to acquire, once. Repairs
    # are not stored here: a device has one purchase
    # price and many service costs, and those live in
    # device_service_records.
    #
    # Float, because a receipt has cents. The Vehicle
    # side stores cost as whole dollars; House keeps
    # the change.
    # ----------------------------------------------

    purchase_price = Column(
        Float,
        nullable=True
    )

    purchased_on = Column(
        String,
        nullable=True
    )

    purchase_vendor = Column(
        String,
        nullable=False,
        default=""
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

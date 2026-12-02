# ==================================================
# Place
#
# Where a device lives, inside one house.
#
# Examples:
#     Kitchen
#     Utility Room
#     Garage
#     Garage / Workbench   (place_type = "container")
#
# A place is never shared between houses: two houses
# may both have a Kitchen, and they are different rows.
# ==================================================

from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    ForeignKey
)

from database import Base


class Place(Base):

    __tablename__ = "places"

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

    parent_id = Column(
        Integer,
        ForeignKey("places.id"),
        nullable=True
    )

    name = Column(
        String,
        nullable=False
    )

    place_type = Column(
        String,
        nullable=False,
        default="room"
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

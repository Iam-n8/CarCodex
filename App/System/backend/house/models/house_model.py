# ==================================================
# House
#
# Primary entity for the House domain.
#
# Examples:
#     Home
#     Lake Cabin
#     Rental House
#
# Parcel ID is optional because not all houses
# will have an available county lookup.
# ==================================================

from sqlalchemy import (
    Column,
    Float,
    Integer,
    String,
    Boolean
)

from database import Base


class House(Base):

    __tablename__ = "houses"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    name = Column(
        String
    )

    parcel_id = Column(
        String,
        nullable=True
    )

    address = Column(
        String
    )

    # Stored once at creation (migration 018) and never rebuilt from
    # the address. This is the document folder name, so editing an
    # address cannot strand documents. See B8.
    folder_name = Column(
        String,
        nullable=True
    )

    city = Column(

        String
    )

    county = Column(
        String
    )

    state = Column(
        String
    )

    zip_code = Column(
        String
    )

    property_type = Column(
        String,
        nullable=True
    )

    bedrooms = Column(
        Integer,
        nullable=True
    )

    bathrooms = Column(
        Float,
        nullable=True
    )

    date_acquired = Column(
        String,
        nullable=True
    )

    purchase_price_cents = Column(
        Integer,
        nullable=True
    )

    archived = Column(
        Boolean,
        default=False
    )
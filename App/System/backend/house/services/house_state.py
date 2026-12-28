# --------------------------------------------------
# house_state.py
#
# The single place that decides whether a house, a
# room, or a device is overdue.
#
# Why this file exists: the room tiles, the house
# cards and (next) the dashboard all show the same
# four-colour state. If each page worked it out for
# itself they would eventually disagree, and "the
# numbers don't match" is the bug we are fixing.
# Every page asks this module instead.
#
# One stored fact per plan: last_performed_on. The
# due date is only ever calculated, so the two can
# never drift apart.
# --------------------------------------------------

import calendar
import datetime


# A tile is a summary, and a summary warns earlier
# than the device page does: 90 days here, 30 days
# on a device's own row.
DUE_SOON_DAYS = 90

RAG_RANK = {
    "none": 0,
    "ok": 1,
    "soon": 2,
    "late": 3,
}


def add_months(start, months: int):
    """Add whole months, clamping 31 Jan + 1 -> 28/29 Feb."""
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return datetime.date(year, month, day)


def parse_date(value):
    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None


def next_due(last_performed_on, interval_months):
    start = parse_date(last_performed_on)
    if start is None or not interval_months:
        return None
    return add_months(start, int(interval_months))


def rag_bucket(days):
    """Turn "days until due" into one of four buckets."""
    if days is None:
        return "none"
    if days < 0:
        return "late"
    if days <= DUE_SOON_DAYS:
        return "soon"
    return "ok"


def device_state(plans, today):
    """Worst status across one device's plans."""
    state = {"status": "none", "days": None, "late": 0, "soon": 0}

    for plan in plans:
        due = next_due(plan.last_performed_on, plan.interval_months)
        days = (due - today).days if due else None
        bucket = rag_bucket(days)

        if RAG_RANK[bucket] > RAG_RANK[state["status"]]:
            state["status"] = bucket
        if bucket == "late":
            state["late"] += 1
        elif bucket == "soon":
            state["soon"] += 1
        if days is not None and (
            state["days"] is None or days < state["days"]
        ):
            state["days"] = days

    return state


def merge_state(target, extra):
    """Fold one device's (or room's) state into a bigger one."""
    if RAG_RANK[extra["status"]] > RAG_RANK[target["status"]]:
        target["status"] = extra["status"]

    target["late"] += extra["late"]
    target["soon"] += extra["soon"]
    target["devices"] += 1

    if extra["days"] is not None and (
        target["days"] is None or extra["days"] < target["days"]
    ):
        target["days"] = extra["days"]

    return target


def empty_state():
    return {"status": "none", "days": None, "late": 0, "soon": 0, "devices": 0}


def hint(days):
    """Short right-hand text for a device row."""
    if days is None:
        return "not scheduled"
    if days < 0:
        return "{} day{} overdue".format(-days, "" if days == -1 else "s")
    if days == 0:
        return "due today"
    if days <= DUE_SOON_DAYS:
        return "in {} day{}".format(days, "" if days == 1 else "s")
    return "in {} months".format(max(1, round(days / 30)))


def summary(state):
    """
    One short line for a tile: the thing a person
    actually wants to know. Deliberately says
    "on time" rather than "up to date" on a house
    card, and names the count when something is late.
    """
    if state["status"] == "late":
        return "{} overdue".format(state["late"])
    if state["status"] == "soon":
        return "{} due soon".format(state["soon"])
    if state["status"] == "none":
        return "not scheduled"
    return "up to date"


# --------------------------------------------------
# Rolling many houses up at once
#
# The house list and the dashboard both need the
# state of every house on one page. Two queries per
# page, not two per house.
# --------------------------------------------------

def house_states(db, house_ids, today=None):
    """
    Return {house_id: state} for a list of house ids.

    state is the usual four-colour dict plus:
      devices - devices in the house
      rooms   - rooms in the house
    """
    from house.models.place_model import Place
    from house.models.device_model import Device
    from house.models.maintenance_plan_model import MaintenancePlan

    today = today or datetime.date.today()

    ids = [int(i) for i in house_ids]

    result = {}

    for house_id in ids:
        result[house_id] = empty_state()
        result[house_id]["rooms"] = 0

    if not ids:
        return result

    devices = db.query(Device).filter(
        Device.house_id.in_(ids),
        Device.archived == False
    ).all()

    rooms = db.query(Place).filter(
        Place.house_id.in_(ids),
        Place.archived == False
    ).all()

    plans = db.query(MaintenancePlan).join(
        Device, Device.id == MaintenancePlan.device_id
    ).filter(
        Device.house_id.in_(ids),
        Device.archived == False,
        MaintenancePlan.archived == False
    ).all()

    for room in rooms:
        if room.house_id in result:
            result[room.house_id]["rooms"] += 1

    plans_by_device = {}

    for plan in plans:
        plans_by_device.setdefault(plan.device_id, []).append(plan)

    # Every device counts as a device even with no plan,
    # so a house of five appliances never reads "0".
    states = {}

    for device in devices:
        states[device.id] = device_state(
            plans_by_device.get(device.id, []),
            today
        )

    for device in devices:
        if device.house_id in result:
            merge_state(result[device.house_id], states[device.id])

    return result


def house_state(db, house_id, today=None):
    """One house's state, same shape as house_states()."""
    return house_states(db, [house_id], today=today)[int(house_id)]

# --------------------------------------------------
# vehicle_state.py
#
# The single place that decides whether a vehicle
# needs attention.
#
# The twin of house/services/house_state.py: the
# vehicles list, the dashboard and (next) anything
# else that shows a colour all ask this module. No
# page works the state out for itself, so no two
# pages can disagree.
#
# It does NOT calculate due dates. helpers/
# maintenance_due.py already does that, and the
# Maintenance Due page already trusts it. This
# module only turns its answer into a rail colour
# and a sentence.
#
# Rail rule: the WORST item wins, not the most
# common one. Three due soon and one overdue is
# RED, because one thing being overdue is what
# matters.
# --------------------------------------------------

from helpers.maintenance_due import (
    calculate_vehicle_maintenance_due
)

# A vehicle is set up once one of the three
# baseline modes has been chosen. Until then it
# cannot be assessed, so it is red.
BASELINE_MODES = (
    "new_vehicle",
    "purchase_reset",
    "as_is"
)

RAIL_RANK = {
    "none": 0,
    "ok": 1,
    "soon": 2,
    "late": 3
}


# --------------------------------------------------
# Small formatting helpers
# --------------------------------------------------

def miles(number):
    """1706 -> '1,706 mi'"""
    if number is None:
        return ""
    return "{:,} mi".format(int(round(abs(number))))


def plural(count, word):
    return "{} {}{}".format(
        count,
        word,
        "" if count == 1 else "s"
    )


def has_baseline(vehicle):
    """Has the user chosen how this vehicle's history is treated?"""
    mode = (vehicle.maintenance_baseline_mode or "").strip()
    return mode in BASELINE_MODES


# --------------------------------------------------
# One item -> one phrase
# --------------------------------------------------

def item_hint(item):
    """
    A short, specific phrase for a single schedule
    item. Mileage wins over date when both are set,
    because a mileage interval is the thing the
    owner actually acts on (the sticker on the
    windscreen).

    Returns (phrase, is_overdue).
    """
    miles_to_go = item.get("miles_to_go")
    months_to_go = item.get("months_to_go")

    if miles_to_go is not None:

        if miles_to_go < 0:
            return (
                "{} overdue".format(miles(-miles_to_go)),
                True
            )

        if miles_to_go == 0:
            return ("due now (mileage)", True)

        return ("{} to go".format(miles(miles_to_go)), False)

    if months_to_go is not None:

        if months_to_go < 0:
            return (
                "{} overdue".format(
                    plural(int(round(-months_to_go)), "month")
                ),
                True
            )

        if months_to_go == 0:
            return ("due this month", True)

        return (
            "due in {}".format(plural(max(1, int(round(months_to_go))), "month")),
            False
        )

    return ("not scheduled", False)


def item_line(item):
    """'1,706 mi overdue · Oil Change'"""
    phrase, _ = item_hint(item)
    name = (item.get("item_name") or "Service").strip()
    return "{} · {}".format(phrase, name)


# --------------------------------------------------
# One vehicle -> one rail
# --------------------------------------------------

def vehicle_state(db, vehicle, summary=None, today=None):
    """
    The state of one vehicle.

    summary lets a caller pass in an already
    calculated maintenance summary, so the dashboard
    does not pay for it twice.

    Status is one of:
      late  - overdue, OR no baseline chosen, OR history unknown
      soon  - nothing overdue but something is close
      ok    - everything in date and in mileage
      none  - nothing scheduled at all
    """
    if summary is None:
        summary = calculate_vehicle_maintenance_due(db, vehicle.id)

    due_items = summary.get("due_items") or []
    good_items = [
        item for item in (summary.get("all_items") or [])
        if item.get("status") == "GOOD"
    ]
    unknown_items = summary.get("history_needed_items") or []

    counts = {
        "late": sum(
            1 for item in due_items
            if item.get("status") == "OVERDUE"
        ),
        "soon": sum(
            1 for item in due_items
            if item.get("status") == "DUE SOON"
        ),
        "unknown": len(unknown_items),
        "good": len(good_items)
    }

    state = {
        "status": "none",
        "pill": "",
        "reason": "",
        "detail": "",
        "counts": counts,
        "setup": has_baseline(vehicle)
    }

    # ----------------------------------------------
    # Not set up: red, and nothing else matters.
    # The due page hides these items, so the card
    # is the only place that catches it.
    # ----------------------------------------------

    if not state["setup"]:

        state["status"] = "late"
        state["pill"] = "set maintenance baseline"
        state["reason"] = "Pick how this vehicle's history is treated"

        waiting = []

        if counts["late"]:
            waiting.append("{} overdue".format(counts["late"]))
        if counts["soon"]:
            waiting.append("{} due soon".format(counts["soon"]))
        if counts["unknown"]:
            waiting.append(
                "{} with no history".format(counts["unknown"])
            )

        state["detail"] = " · ".join(waiting)

        return state

    # ----------------------------------------------
    # Worst item wins.
    # ----------------------------------------------

    overdue = [
        item for item in due_items
        if item.get("status") == "OVERDUE"
    ]
    soon = [
        item for item in due_items
        if item.get("status") == "DUE SOON"
    ]

    if overdue:

        overdue.sort(
            key=lambda item: item.get("miles_to_go")
            if item.get("miles_to_go") is not None else 0
        )

        state["status"] = "late"
        state["pill"] = "{} overdue".format(counts["late"])
        state["reason"] = item_line(overdue[0])

    elif soon:

        state["status"] = "soon"
        state["pill"] = "{} due soon".format(counts["soon"])
        state["reason"] = item_line(soon[0])

    elif unknown_items:

        # Baseline chosen, but no service history and
        # no usable baseline for some items: neither
        # done nor assessable. Red, because the answer
        # to "when was this last done" is unknown.
        state["status"] = "late"
        state["pill"] = "history unknown"
        state["reason"] = "{} no service history".format(
            plural(len(unknown_items), "item")
        )

    elif good_items:

        state["status"] = "ok"
        next_item = summary.get("next_due_item")

        if next_item:
            state["reason"] = "Next: {}".format(item_line(next_item))
        else:
            state["reason"] = "Up to date"

    else:

        state["status"] = "none"
        state["reason"] = "No schedule items"

    # ----------------------------------------------
    # Detail line: what else is going on, briefly.
    # ----------------------------------------------

    extras = []

    if state["status"] == "late" and counts["soon"]:
        extras.append("+{} due soon".format(counts["soon"]))

    if state["status"] in ("late", "soon") and counts["good"]:
        extras.append("{} up to date".format(counts["good"]))

    if state["status"] == "ok" and counts["unknown"]:
        extras.append("{} unknown".format(counts["unknown"]))

    state["detail"] = " · ".join(extras)

    return state


def vehicle_states(db, vehicles, today=None):
    """
    {vehicle_id: state} for a list of vehicles, so a
    page pays for one pass rather than one per card.
    """
    return {
        vehicle.id: vehicle_state(db, vehicle, today=today)
        for vehicle in vehicles
    }


# --------------------------------------------------
# One vehicle -> the rows a detail page shows
# --------------------------------------------------

MAX_ROWS = 8


def due_block(db, vehicle, summary=None):
    """
    The Overdue / Due soon block for the vehicle
    detail page. Same source as the card, so the
    list page and the detail page cannot disagree.

    Returns:
      status  late / soon / ok / none   (rail colour)
      rows    overdue first, then due soon
      more    how many rows were not shown
      headline  '1 overdue · 2 due soon'
      scheduled  how many items exist in total
      setup   has a baseline mode been chosen
    """
    if summary is None:
        summary = calculate_vehicle_maintenance_due(db, vehicle.id)

    due_items = summary.get("due_items") or []
    all_items = summary.get("all_items") or []
    unknown_items = summary.get("history_needed_items") or []

    overdue = [
        item for item in due_items
        if item.get("status") == "OVERDUE"
    ]
    soon = [
        item for item in due_items
        if item.get("status") == "DUE SOON"
    ]

    # Worst first, and within a bucket the thing
    # furthest past (or closest) leads.
    def urgency(item):
        value = item.get("miles_to_go")
        if value is None:
            value = (item.get("months_to_go") or 0) * 1000
        return value

    overdue.sort(key=urgency)
    soon.sort(key=urgency)

    rows = []

    for item in overdue + soon:
        phrase, _ = item_hint(item)
        rows.append({
            "name": (item.get("item_name") or "Service").strip(),
            "phrase": phrase,
            "status": "late" if item.get("status") == "OVERDUE" else "soon",
            "estimated": bool(item.get("is_estimated"))
        })

    block = {
        "status": "none",
        "rows": rows[:MAX_ROWS],
        "more": max(0, len(rows) - MAX_ROWS),
        "headline": "",
        "scheduled": len(all_items),
        "setup": has_baseline(vehicle),
        "unknown": len(unknown_items)
    }

    # Not set up: the due page hides these items,
    # so say so here rather than show nothing.
    if not block["setup"]:

        block["status"] = "late"
        block["headline"] = "Set maintenance baseline"
        block["rows"] = []
        block["more"] = 0

        return block

    if overdue or soon:
        block["status"] = "late" if overdue else "soon"

        parts = []

        if overdue:
            parts.append("{} overdue".format(len(overdue)))
        if soon:
            parts.append("{} due soon".format(len(soon)))

        block["headline"] = " · ".join(parts)

        return block

    if unknown_items:
        block["status"] = "late"
        block["headline"] = "{} with no service history".format(
            plural(len(unknown_items), "item")
        )
        return block

    if all_items:
        block["status"] = "ok"
        block["headline"] = "Nothing due"
        return block

    block["status"] = "none"
    block["headline"] = "No maintenance scheduled"

    return block

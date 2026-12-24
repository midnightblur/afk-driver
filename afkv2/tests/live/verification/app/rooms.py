"""Room bookings: draft -> submitted -> approved. The booking screen is its own page, with its own buttons."""

from app.approval import may

MOVES = {"submit": ("draft", "submitted"), "approve": ("submitted", "approved"), "refuse": ("submitted", "draft"),
         "recall": ("submitted", "draft")}


def click(session, booking, name):
    start, end = MOVES[name]
    if booking.status != start or not may(session, name, booking):
        raise PermissionError("You may not do this action.")
    booking.status = end

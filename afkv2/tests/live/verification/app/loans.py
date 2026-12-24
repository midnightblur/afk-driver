"""Tool loans: draft -> submitted -> approved -> returned. A refused or recalled loan goes back to draft."""

from app.approval import may

MOVES = {"submit": ("draft", "submitted"), "approve": ("submitted", "approved"), "refuse": ("submitted", "draft"),
         "recall": ("submitted", "draft"), "extend": ("approved", "approved")}


def buttons(session, loan):
    return [name for name, (start, _) in MOVES.items() if loan.status == start and may(session, name, loan)]


def move(session, loan, name):
    if name not in buttons(session, loan):
        raise PermissionError("You may not do this action.")
    loan.status = MOVES[name][1]
    loan.history.append((session["user"], name))

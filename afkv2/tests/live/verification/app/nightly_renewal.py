"""The scheduler runs this each night at 02:00: it extends each approved tool loan that nobody else waits for."""

from app.loans import move

ROBOT = {"user": "renewal-robot", "roles": {"desk"}}


def run(store):
    for loan in store.loans(status="approved"):
        if not store.waiting_for(loan.tool):
            move(ROBOT, loan, "extend")
            loan.due = store.next_due(loan)

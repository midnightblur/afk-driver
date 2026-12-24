"""The report for the head of desk: how many loans and bookings were approved, by the name of who approved each."""


def report(store, month):
    lines = {}
    for request in store.requests(month=month):
        for user, name in request.history:
            if name == "approve":
                lines[user] = lines.get(user, 0) + 1
    return lines

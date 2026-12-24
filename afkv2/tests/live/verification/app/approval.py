"""Who may do what with a request. The screens show a button only when `may` answers True, and each action asks again."""

ALLOWED = {"submit": "borrower", "approve": "desk", "refuse": "desk", "recall": "borrower", "extend": "desk"}


def may(session, action, request):
    return ALLOWED[action] in session["roles"]

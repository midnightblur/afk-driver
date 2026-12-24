"""The sign-in page. A user gets the roles of the job title that the staff list holds."""

ROLES_OF_TITLE = {"member": {"borrower"}, "desk clerk": {"borrower", "desk"}, "head of desk": {"borrower", "desk", "admin"}}


def sign_in(form, staff):
    person = staff.check(form["name"], form["password"])
    return {"user": person.name, "roles": ROLES_OF_TITLE.get(person.title, set())}

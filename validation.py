"""Rules for a new ticket, shared by the Join form (app.py) and the API (api.py).

Keeping them in one place means the API cannot accept anything the form would
refuse, even when someone skips the form and sends a request by hand.
The database constraints from Week 4 are still the last line of defence.
"""
SIZES = ["XS", "S", "M", "L", "XL", "2XL"]


def validate_ticket(name, section, item1, size1, item2, size2, valid_items):
    """Returns a dict of field name -> message. An empty dict means everything is valid."""
    errors = {}
    if not name or len(name) > 80:
        errors["name"] = "Enter your name (up to 80 characters)."
    if not section or len(section) > 30:
        errors["section"] = "Enter your class section (up to 30 characters)."
    if item1 not in valid_items:
        errors["item1"] = "Choose an item."
    if size1 not in SIZES:
        errors["size1"] = "Choose a size."

    # Item 2 is optional, but if either field is filled in, both must be valid.
    if item2 is not None or size2:
        if item2 not in valid_items:
            errors["item2"] = "Choose an item, or clear the size."
        elif item2 == item1:
            errors["item2"] = "Choose a different item from Item 1."
        if size2 not in SIZES:
            errors["size2"] = "Choose a size."
    return errors

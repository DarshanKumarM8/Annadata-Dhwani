"""Phone number rules shared by registration, the farmer import and the agent screens. Owner: Darshan."""
import re


def normalise_phone(raw: str) -> str | None:
    """Indian mobile to E.164 (+91XXXXXXXXXX), or None. Accepts spaces, dashes, a leading 0, 91 or +91."""
    d = re.sub(r"[\s\-().]", "", raw or "")
    if d.startswith("+"):
        d = d[1:]
        if not d.startswith("91"):
            return None
    elif len(d) == 12 and d.startswith("91"):
        pass
    elif len(d) == 11 and d.startswith("0"):
        d = "91" + d[1:]
    elif len(d) == 10:
        d = "91" + d
    if not re.fullmatch(r"91[6-9]\d{9}", d):
        return None
    return "+" + d


def mask(phone: str) -> str:
    return "+91•••••" + phone[-4:]

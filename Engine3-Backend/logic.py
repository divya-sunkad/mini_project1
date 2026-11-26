"""ENGINE 3: Logic & Rule - pure business rules (no DB, easy to test)."""
import math
import re
from datetime import date

USN_PATTERN = re.compile(r"^01FE\d{2}[A-Z]{3}\d{3}$")
DEFAULT_THRESHOLD = 75.0


def validate_usn(usn: str) -> bool:
    return bool(USN_PATTERN.match(usn or ""))


def percentage(present: int, total: int) -> float:
    if total <= 0:
        return 0.0
    if present < 0 or present > total:
        raise ValueError("present must be between 0 and total")
    return round(100 * present / total, 2)


def is_shortage(present: int, total: int, threshold: float = DEFAULT_THRESHOLD) -> bool:
    return total > 0 and percentage(present, total) < threshold


def classes_needed(present: int, total: int, threshold: float = DEFAULT_THRESHOLD) -> int:
    """Consecutive classes to attend to reach the threshold."""
    if not 0 < threshold < 100:
        raise ValueError("threshold must be between 0 and 100 (exclusive)")
    t = threshold / 100
    need = (t * total - present) / (1 - t)
    return max(0, math.ceil(round(need, 9)))


def shortage_message(name: str, subject: str, present: int, total: int,
                     threshold: float = DEFAULT_THRESHOLD) -> str:
    pct = percentage(present, total)
    n = classes_needed(present, total, threshold)
    return (f"Dear {name}, your attendance in {subject} is {pct}% ({present}/{total} classes), "
            f"below the required {threshold:g}%. Attend the next {n} classes without absence "
            f"to reach {threshold:g}%.")


def validate_class_date(d: date) -> None:
    if d > date.today():
        raise ValueError("class_date cannot be in the future")

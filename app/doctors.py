"""Demo list of hospital doctors and available schedules."""

from typing import List, Dict

DOCTORS: List[Dict[str, str]] = [
    {
        "id": "doc-1",
        "name": "Dr. Aarav Sharma",
        "department": "General Medicine",
        "availability": "Mon–Sat, 9:00 AM – 2:00 PM",
        "consultation_fee": "Free / OPD",
    },
    {
        "id": "doc-2",
        "name": "Dr. Priya Nair",
        "department": "Dental",
        "availability": "Mon–Sat, 10:00 AM – 4:00 PM",
        "consultation_fee": "Free / OPD",
    },
    {
        "id": "doc-3",
        "name": "Dr. Rohan Verma",
        "department": "Pediatrics",
        "availability": "Mon–Fri, 9:30 AM – 1:30 PM",
        "consultation_fee": "Free / OPD",
    },
    {
        "id": "doc-4",
        "name": "Dr. Meera Iyer",
        "department": "Cardiology",
        "availability": "Tue–Sat, 11:00 AM – 5:00 PM",
        "consultation_fee": "Free / OPD",
    },
]


def format_doctors_for_prompt() -> str:
    """Return a concise text list of doctors for the AI system prompt."""
    lines = []
    for doc in DOCTORS:
        lines.append(
            f"- {doc['name']} ({doc['department']}) — Available: {doc['availability']}"
        )
    return "\n".join(lines)

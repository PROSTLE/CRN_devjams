"""
utils/greeting_utils.py — the TTS-voiced greeting at session start
(Section 7, Live session screen).

Deliberately warm and unclinical (Section 7's "reads as a journaling
app, not an assessment tool"). Does NOT reference tension/resilience
scores, distortion types, or any live measurement — Section 7 mandates
no visible/audible scores during the session itself.
"""

from datetime import datetime
from typing import Optional


def build_greeting(patient_first_name: str, is_first_session: bool, last_session_days_ago: Optional[int]) -> str:
    if is_first_session:
        return (
            f"Hi {patient_first_name}, welcome. This is just a space to talk through your day — "
            "there's no right way to do this. Whenever you're ready, tell me what's been on your mind."
        )
    if last_session_days_ago is not None and last_session_days_ago >= 3:
        return (
            f"Hey {patient_first_name}, good to have you back. It's been a few days — "
            "no need to catch me up on everything, just start wherever feels natural."
        )
    return f"Hi {patient_first_name}. Let's pick up where you left off — what's on your mind today?"

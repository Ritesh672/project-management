"""Every way a plan can fail has a sentence for the screen."""

from app.ai.plan_errors import MESSAGES
from app.models.enums import PlanError


def test_every_error_code_has_a_message() -> None:
    assert set(MESSAGES) == set(PlanError)
    assert all(message.endswith(".") for message in MESSAGES.values())

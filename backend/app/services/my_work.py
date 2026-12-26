"""My work: the signed-in person's tasks, grouped by when they need doing."""

from datetime import datetime, time, timedelta

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.models import User
from app.repositories.tasks import TaskRepository
from app.schemas.my_work import MyWorkCounts, MyWorkGroups, MyWorkSummary, TaskGroup
from app.services.tasks import to_task_read

GROUP_LIMIT = 50  # an employee rarely holds more; the totals stay exact either way
RECENT_DAYS = 7  # "recently done" is today and the six days before it


class MyWorkService:
    """Builds the employee home screen. Admins hold no open tasks, so theirs is all but empty."""

    def __init__(self, session: Session, clock: Clock) -> None:
        self.clock = clock
        self.tasks = TaskRepository(session)

    def summary(self, actor: User) -> MyWorkSummary:
        """Counts for the attention strip and the grouped tasks, all against the team's today."""
        today = self.clock.today()
        first_recent_day = today - timedelta(days=RECENT_DAYS - 1)
        done_since = datetime.combine(first_recent_day, time.min, tzinfo=self.clock.timezone)
        slices = self.tasks.my_work(actor.id, today=today, done_since=done_since, limit=GROUP_LIMIT)
        groups = {
            name: TaskGroup(items=[to_task_read(t, today) for t in s.items], total=s.total)
            for name, s in slices.items()
        }
        return MyWorkSummary(
            today=today,
            counts=MyWorkCounts(
                overdue=slices["overdue"].total,
                due_today=slices["today"].total,
                due_next_7_days=slices["next_7_days"].total,
                blocked=self.tasks.count_blocked(actor.id),
            ),
            groups=MyWorkGroups(**groups),
        )

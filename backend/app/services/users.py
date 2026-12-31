"""People: accounts, invites, role changes and deactivation."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.core.security import hash_password
from app.models import User
from app.models.enums import IssueEventKind, Role
from app.repositories.issues import IssueRepository
from app.repositories.users import UserRepository, UserWorkloadRow
from app.schemas.common import Page
from app.schemas.users import (
    AdminCreate,
    InviteEmailRead,
    UserCreate,
    UserRead,
    UserUpdate,
    UserWithWorkload,
)
from app.services.common import unique_or_conflict
from app.services.links import issue_password_link
from app.services.notifications import NotificationService

EMAIL_UNIQUE = "uq_users_email"
Delivery = Literal["email", "link"]


@dataclass(frozen=True)
class Invite:
    """How a person gets their set-password link: queued in an email, or a link to copy."""

    user: User
    delivery: Delivery
    url: str | None = None
    expires_at: datetime | None = None


def _with_workload(row: UserWorkloadRow, invite: InviteEmailRead | None) -> UserWithWorkload:
    user, open_tasks, open_hours, overdue_tasks, week_hours = row
    return UserWithWorkload(
        **UserRead.model_validate(user).model_dump(),
        open_tasks=open_tasks,
        open_hours=float(open_hours),
        week_hours=float(week_hours),
        overdue_tasks=overdue_tasks,
        invite_email=invite,
    )


class UserService:
    """Business rules about people. Routes make sure only admins reach it."""

    def __init__(self, session: Session, clock: Clock, settings: Settings) -> None:
        self.session = session
        self.clock = clock
        self.settings = settings
        self.users = UserRepository(session)
        self.issues = IssueRepository(session)
        self.notifications = NotificationService(session, clock, settings)

    # reading

    def list(
        self,
        *,
        search: str | None = None,
        role: Role | None = None,
        include_inactive: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Page[UserWithWorkload]:
        """People with their workload: over capacity this week first, then by name."""
        rows, total = self.users.list_with_workload(
            today=self.clock.today(),
            search=search,
            role=role,
            include_inactive=include_inactive,
            limit=limit,
            offset=offset,
        )
        invites = self._invite_states([r[0] for r in rows])
        return Page(
            items=[_with_workload(r, invites.get(r[0].id)) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get(self, user_id: int) -> UserWithWorkload:
        """One person with their workload, or 404."""
        row = self.users.get_with_workload(user_id, self.clock.today())
        if row is None:
            raise NotFoundError(f"Person {user_id} not found.")
        return _with_workload(row, self._invite_states([row[0]]).get(user_id))

    # writing

    def create(self, data: UserCreate) -> Invite:
        """Add a person who sets their own password: their invite is queued as an email, or,
        with email off, the link is returned to copy."""
        self._ensure_email_free(data.email)
        with self._email_unique(data.email):
            user = self.users.add(User(**data.model_dump()))
            invite = self._invite(user, "email" if self.settings.mail_enabled else "link")
            self.session.commit()
        return invite

    def create_admin(self, data: AdminCreate) -> User:
        """The first admin, with a password set directly (used by the command line)."""
        self._ensure_email_free(data.email)
        with self._email_unique(data.email):
            user = self.users.add(
                User(
                    name=data.name,
                    email=data.email,
                    role=Role.ADMIN,
                    password_hash=hash_password(data.password),
                )
            )
            self.session.commit()
        return user

    def update(self, acting: User, user_id: int, data: UserUpdate) -> User:
        """Apply an admin's changes.

        Admins can't deactivate or demote themselves, which also guarantees that at least one
        active admin always remains: the one making the change. Two rules keep the rest of the
        data valid: only active employees hold open tasks and unfinished issues, and only active
        admins manage projects.
        """
        changes = data.model_dump(exclude_unset=True)
        # Lock order, the same in every path, so two of these can't deadlock: first the active
        # admins (in id order) when access may change, then the person being changed. Locking
        # the person makes an assignment or handover that is checking them wait, and vice versa.
        active_admins: set[int] = set()
        if changes.keys() & {"role", "is_active"}:
            active_admins = self.users.lock_active_admin_ids()
        user = self._get_for_update(user_id)
        is_self = user.id == acting.id
        if is_self and changes.get("is_active") is False:
            raise ConflictError("You can't deactivate your own account.")
        if is_self and changes.get("role") == Role.EMPLOYEE:
            raise ConflictError("You can't change your own role.")
        if "email" in changes:
            self._ensure_email_free(changes["email"], except_id=user.id)

        new_role = changes.get("role", user.role)
        new_job_role = changes.get("job_role", user.job_role)
        if new_role == Role.EMPLOYEE and new_job_role is None:
            raise BusinessRuleError(
                "Employees need a job role, such as 'Backend developer'.",
                field="job_role",
            )

        new_active = changes.get("is_active", user.is_active)
        stops_managing = user.role == Role.ADMIN and (new_role != Role.ADMIN or not new_active)
        # Re-check with the admins locked above (stops_managing implies a role or active change):
        # the acting admin may have been demoted a moment ago by the very person they are now
        # demoting, which would leave nobody in charge. The set taken under those locks is
        # reused, not queried again, so no admin is ever locked out of id order.
        nobody_left = acting.id not in active_admins or not active_admins - {user.id}
        if stops_managing and user.is_active and nobody_left:
            raise ConflictError("Your own admin access changed a moment ago. Reload and try again.")
        if stops_managing and (managed := self.users.managed_project_names(user.id)):
            raise ConflictError(
                f"{user.name} manages {', '.join(managed)}. Choose a new manager first.",
                details={"projects": managed},
            )
        stops_holding_tasks = user.role == Role.EMPLOYEE and (
            new_role != Role.EMPLOYEE or not new_active
        )
        if new_active is False:
            # An unused invite or reset link must not come back if they are reactivated later,
            # and an invite still waiting to be emailed must not go out.
            user.password_token_hash = None
            user.password_token_expires_at = None
            self.notifications.skip_invites(user.id, "The person was deactivated.")

        readdressed = "email" in changes and changes["email"] != user.email
        known_as = user.name  # when their issues were theirs, for the issues' history
        for field, value in changes.items():
            setattr(user, field, value)
        if readdressed and not user.has_password and new_active:
            # A link already sent to the old (perhaps mistyped) address must stop working; with
            # email on, a fresh invite goes to the corrected one, so the list tells the truth.
            user.password_token_hash = None
            user.password_token_expires_at = None
            self.notifications.queue_invite(user)
        # The person is saved before their work is locked. A new email address, a unique value that
        # rows could refer to, makes PostgreSQL wait for every row being written about the person:
        # by a change to one of their tasks, say, which would in turn wait for the task.
        with self._email_unique(user.email):
            self.session.flush()
        if stops_holding_tasks:
            self.users.unassign_open_tasks(user.id)
            self._unassign_issues(acting, user, known_as)
        self.session.commit()
        return user

    def reissue_link(self, user_id: int, send: Delivery | None = None) -> Invite:
        """A new invite (emailed, or a link to copy) or a reset link; any older link stops
        working. Email is only for someone who hasn't set a password, and only with email on.

        Locks the person's row, as the email sender does before making an emailed link, so a
        link copied here and an invite being sent can't both end up working.
        """
        user = self._get_for_update(user_id)
        if not user.is_active:
            raise ConflictError("Reactivate this person before sending them a link.")
        can_email = self.settings.mail_enabled and not user.has_password
        if send == "email" and not can_email:
            why = (
                "Email is off on this server"
                if not self.settings.mail_enabled
                else f"{user.name} has already set a password: copy a reset link instead"
            )
            raise BusinessRuleError(f"{why}.", field="send")
        invite = self._invite(user, send or ("email" if can_email else "link"))
        self.session.commit()
        return invite

    # helpers

    def _unassign_issues(self, acting: User, user: User, name: str) -> None:
        """Leave the person's unfinished issues with nobody, each with an event saying so;
        resolved and closed ones keep who dealt with them."""
        for issue in self.issues.unfinished_of(user.id):
            issue.assignee_id = None
            self.issues.record(issue, acting, IssueEventKind.ASSIGNED, self.clock.now(), old=name)

    def _get_or_404(self, user_id: int) -> User:
        user = self.users.get(user_id)
        if user is None:
            raise NotFoundError(f"Person {user_id} not found.")
        return user

    def _get_for_update(self, user_id: int) -> User:
        user = self.users.get_for_update(user_id)
        if user is None:
            raise NotFoundError(f"Person {user_id} not found.")
        return user

    def _email_unique(self, email: str) -> AbstractContextManager[None]:
        return unique_or_conflict(self.session, EMAIL_UNIQUE, self._email_conflict(email))

    @staticmethod
    def _email_conflict(email: str) -> ConflictError:
        return ConflictError(f"Someone already uses {email}.", field="email")

    def _ensure_email_free(self, email: str, except_id: int | None = None) -> None:
        existing = self.users.get_by_email(email)
        if existing is not None and existing.id != except_id:
            raise self._email_conflict(email)

    def _invite(self, user: User, delivery: Delivery) -> Invite:
        """Queue an invite email, or make a link to copy (which stops any queued email)."""
        if delivery == "email":
            # Any older link stops working now, not when the email goes out.
            user.password_token_hash = None
            user.password_token_expires_at = None
            self.notifications.queue_invite(user)
            return Invite(user, "email")
        self.notifications.skip_invites(user.id, "A link was copied instead.")
        url, expires = issue_password_link(user, self.clock, self.settings)
        return Invite(user, "link", url, expires)

    def _invite_states(self, users: Sequence[User]) -> dict[int, InviteEmailRead]:
        return self.notifications.invite_states([u.id for u in users if not u.has_password])

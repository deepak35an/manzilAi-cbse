import uuid
from datetime import datetime

from sqlalchemy import String, Integer, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AiUsageLog(Base):
    """One row per successful LLM call: how many tokens it consumed.

    Only token COUNTS are stored -- never prompts or responses.

    ``user_id`` / ``org_id`` use ON DELETE SET NULL so an organization's usage
    totals stay accurate (and billable) after a student or org is removed.
    """

    __tablename__ = "ai_usage_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    org_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True
    )
    # grading | summary | performance_report | study_plan | question_generation | job | other
    feature: Mapped[str] = mapped_column(String(50), default="other")
    model: Mapped[str] = mapped_column(String(100), default="")

    # Context length consumed by the call:
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)     # prompt
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)    # answer + thinking (billed output)
    thinking_tokens: Mapped[int] = mapped_column(Integer, default=0)  # informational subset of output_tokens
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)     # input_tokens + output_tokens

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index("ix_ai_usage_logs_org_created", "org_id", "created_at"),
        Index("ix_ai_usage_logs_user_created", "user_id", "created_at"),
    )

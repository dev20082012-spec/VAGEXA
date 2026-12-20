"""Current statements are those no later reprocess has superseded."""

import uuid
from typing import cast

from sqlalchemy import Select, select

from vagexa.adapters.persistence.models import Statement


def superseded_statement_ids() -> Select[tuple[uuid.UUID | None]]:
    return cast(
        Select[tuple[uuid.UUID | None]],
        select(Statement.supersedes_statement_id).where(Statement.supersedes_statement_id.is_not(None)),
    )

from typing import Any

from sftkit.database import Connection
from sftkit.error import AccessDenied, InvalidArgument

from abrechnung.domain.groups import GroupMember
from abrechnung.domain.users import User


async def check_group_permissions(
    conn: Connection,
    group_id: int,
    user: User,
    is_owner: bool = False,
    can_write: bool = False,
    allow_archived: bool = True,
) -> GroupMember:
    """
    Checks that the user is a member of the group and has the requested permissions.
    Unless `allow_archived` is set, the check also fails if the group is archived, i.e. read-only.
    """
    membership = await conn.fetch_maybe_one(
        GroupMember,
        "select g.*, u.username from group_membership g "
        "join usr u on g.user_id = u.id "
        "where g.group_id = $1 and g.user_id = $2",
        group_id,
        user.id,
    )
    if membership is None:
        raise InvalidArgument("group not found")

    if can_write and not (membership.is_owner or membership.can_write):
        raise AccessDenied("write access to group denied")

    if is_owner and not membership.is_owner:
        raise AccessDenied("owner access to group denied")

    if not allow_archived and await conn.fetchval("select archived from grp where id = $1", group_id):
        raise AccessDenied("group is archived")

    return membership


async def create_group_log(
    conn: Connection,
    group_id: int,
    user: User,
    type: str,  # pylint: disable=redefined-builtin
    message: str | None = None,
    affected_user_id: int | None = None,
    transaction_id: int | None = None,
    account_id: int | None = None,
    data: dict[str, Any] | None = None,
):
    await conn.execute(
        "insert into group_log (group_id, user_id, type, message, affected, transaction_id, account_id, data) "
        "values ($1, $2, $3, $4, $5, $6, $7, $8)",
        group_id,
        user.id,
        type,
        "" if message is None else message,
        affected_user_id,
        transaction_id,
        account_id,
        data or {},
    )

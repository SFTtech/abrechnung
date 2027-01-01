# pylint: disable=redefined-outer-name
import asyncpg
import pytest
from sftkit.database import Pool
from sftkit.error import InvalidArgument

from abrechnung.application.groups import GroupService
from abrechnung.domain.groups import Group
from abrechnung.domain.users import User

from .conftest import CreateTestAccount, CreateTestEvent, CreateTestUser
from .test_groups import _create_invite


async def test_account_can_only_be_owned_by_one_member(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
):
    account = await create_test_account(dummy_group.id)
    joiner, _ = await create_test_user()
    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    await group_service.join_group(user=joiner, invite_token=token, owned_account_id=account.id)

    # neither the member themself nor a group owner may share it
    with pytest.raises(InvalidArgument):
        await group_service.update_member_owned_account(
            user=dummy_user, group_id=dummy_group.id, member_id=dummy_user.id, owned_account_id=account.id
        )

    # once released it can be taken again
    await group_service.update_member_owned_account(
        user=joiner, group_id=dummy_group.id, member_id=joiner.id, owned_account_id=None
    )
    await group_service.update_member_owned_account(
        user=dummy_user, group_id=dummy_group.id, member_id=dummy_user.id, owned_account_id=account.id
    )


async def test_owned_account_must_be_a_personal_account(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_account: CreateTestAccount,
    create_test_event: CreateTestEvent,
):
    account = await create_test_account(dummy_group.id)
    event = await create_test_event(dummy_group.id, {account.id: 1.0})
    with pytest.raises(InvalidArgument):
        await group_service.update_member_owned_account(
            user=dummy_user, group_id=dummy_group.id, member_id=dummy_user.id, owned_account_id=event.id
        )


async def test_owned_clearing_account_rejected_by_database(
    dummy_group: Group,
    dummy_user: User,
    create_test_account: CreateTestAccount,
    create_test_event: CreateTestEvent,
    db_pool: Pool,
):
    account = await create_test_account(dummy_group.id)
    event = await create_test_event(dummy_group.id, {account.id: 1.0})
    with pytest.raises(asyncpg.CheckViolationError):
        await db_pool.execute(
            "update group_membership set owned_account_id = $1 where group_id = $2 and user_id = $3",
            event.id,
            dummy_group.id,
            dummy_user.id,
        )


async def test_shared_owned_account_rejected_by_database(
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
    db_pool: Pool,
):
    account = await create_test_account(dummy_group.id)
    other_user, _ = await create_test_user()
    await db_pool.execute(
        "update group_membership set owned_account_id = $1 where group_id = $2 and user_id = $3",
        account.id,
        dummy_group.id,
        dummy_user.id,
    )
    with pytest.raises(asyncpg.UniqueViolationError):
        await db_pool.execute(
            "insert into group_membership (group_id, user_id, owned_account_id) values ($1, $2, $3)",
            dummy_group.id,
            other_user.id,
            account.id,
        )

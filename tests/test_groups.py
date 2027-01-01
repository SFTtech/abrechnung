import secrets
from datetime import datetime, timedelta

import asyncpg
import pytest
from asyncpg import Pool
from sftkit.error import AccessDenied, InvalidArgument

from abrechnung.application.accounts import AccountService
from abrechnung.application.export_import import ExportImportService
from abrechnung.application.groups import GroupService
from abrechnung.application.transactions import TransactionService
from abrechnung.domain.accounts import AccountType, NewAccount
from abrechnung.domain.groups import Group, GroupInvite, GroupPreview
from abrechnung.domain.transactions import NewTransaction, UpdateTransaction
from abrechnung.domain.users import User

from .conftest import CreateTestAccount, CreateTestEvent, CreateTestPurchase, CreateTestUser


async def test_basic_invites(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    invite_id = await group_service.create_invite(
        user=dummy_user,
        group_id=dummy_group.id,
        description="",
        single_use=False,
        join_as_editor=False,
        valid_until=datetime.now() + timedelta(days=1),
    )
    invite: GroupInvite = await group_service.get_invite(user=dummy_user, group_id=dummy_group.id, invite_id=invite_id)
    assert not invite.join_as_editor
    assert not invite.single_use

    user2, _ = await create_test_user()

    group_id = await group_service.join_group(user=user2, invite_token=invite.token)
    assert group_id == dummy_group.id


async def test_single_use_invite(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    invite_id = await group_service.create_invite(
        user=dummy_user,
        group_id=dummy_group.id,
        description="",
        single_use=True,
        join_as_editor=False,
        valid_until=datetime.now() + timedelta(days=1),
    )
    invite: GroupInvite = await group_service.get_invite(user=dummy_user, group_id=dummy_group.id, invite_id=invite_id)
    assert invite.single_use

    user2, _ = await create_test_user()
    group_id = await group_service.join_group(user=user2, invite_token=invite.token)
    assert group_id == dummy_group.id

    user3, _ = await create_test_user()
    with pytest.raises(Exception):
        await group_service.join_group(user=user3, invite_token=invite.token)


async def test_invite_without_expiry_date(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    invite_id = await group_service.create_invite(
        user=dummy_user,
        group_id=dummy_group.id,
        description="",
        single_use=True,
        join_as_editor=False,
        valid_until=None,
    )
    invite: GroupInvite = await group_service.get_invite(user=dummy_user, group_id=dummy_group.id, invite_id=invite_id)
    assert invite.valid_until is None

    user2, _ = await create_test_user()
    group_id = await group_service.join_group(user=user2, invite_token=invite.token)
    assert group_id == dummy_group.id


async def test_invite_link_preview(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    invite_id = await group_service.create_invite(
        user=dummy_user,
        group_id=dummy_group.id,
        description="",
        single_use=True,
        join_as_editor=False,
        valid_until=None,
    )
    invite: GroupInvite = await group_service.get_invite(user=dummy_user, group_id=dummy_group.id, invite_id=invite_id)
    assert invite.single_use

    user2, _ = await create_test_user()
    preview: GroupPreview = await group_service.preview_group(user=user2, invite_token=invite.token)
    assert preview.id == dummy_group.id


async def test_archive_group(
    group_service: GroupService,
    dummy_user: User,
):
    group_id = await group_service.create_group(
        user=dummy_user,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )

    await group_service.archive_group(user=dummy_user, group_id=group_id)
    group = await group_service.get_group(user=dummy_user, group_id=group_id)
    assert group.archived
    await group_service.unarchive_group(user=dummy_user, group_id=group_id)
    group = await group_service.get_group(user=dummy_user, group_id=group_id)
    assert not group.archived


async def test_delete_group(
    group_service: GroupService,
    dummy_user: User,
):
    group_id = await group_service.create_group(
        user=dummy_user,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )

    await group_service.delete_group(user=dummy_user, group_id=group_id)


async def test_delete_group_fails_multiple_members(
    group_service: GroupService,
    dummy_user: User,
    create_test_user: CreateTestUser,
    db_pool: Pool,
):
    user2, _ = await create_test_user()
    group_id = await group_service.create_group(
        user=dummy_user,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )
    await db_pool.execute("insert into group_membership (group_id, user_id) values ($1, $2)", group_id, user2.id)

    with pytest.raises(InvalidArgument):
        await group_service.delete_group(user=dummy_user, group_id=group_id)


async def test_owned_account_must_belong_to_group(
    group_service: GroupService,
    account_service: AccountService,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    attacker, _ = await create_test_user()
    attacker_group_id = await group_service.create_group(
        user=attacker,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )
    victim_group_id = await group_service.create_group(
        user=dummy_user,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )
    new_account = NewAccount(type=AccountType.personal, name="acc", description="")
    victim_account_id = await account_service.create_account(
        user=dummy_user, group_id=victim_group_id, account=new_account
    )
    own_account_id = await account_service.create_account(
        user=attacker, group_id=attacker_group_id, account=new_account
    )

    with pytest.raises(InvalidArgument):
        await group_service.update_member_owned_account(
            user=attacker, group_id=attacker_group_id, member_id=attacker.id, owned_account_id=victim_account_id
        )
    with pytest.raises(InvalidArgument):
        await group_service.update_member_owned_account(
            user=attacker, group_id=attacker_group_id, member_id=attacker.id, owned_account_id=999_999_999
        )

    await group_service.update_member_owned_account(
        user=attacker, group_id=attacker_group_id, member_id=attacker.id, owned_account_id=own_account_id
    )

    # the victim can still delete their group
    await group_service.delete_group(user=dummy_user, group_id=victim_group_id)


async def test_owned_account_foreign_group_rejected_by_database(
    group_service: GroupService,
    dummy_user: User,
    dummy_group: Group,
    create_test_account: CreateTestAccount,
    db_pool: Pool,
):
    other_group_id = await group_service.create_group(
        user=dummy_user,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )
    foreign_account = await create_test_account(other_group_id)
    own_account = await create_test_account(dummy_group.id)

    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await db_pool.execute(
            "update group_membership set owned_account_id = $1 where group_id = $2 and user_id = $3",
            foreign_account.id,
            dummy_group.id,
            dummy_user.id,
        )

    await db_pool.execute(
        "update group_membership set owned_account_id = $1 where group_id = $2 and user_id = $3",
        own_account.id,
        dummy_group.id,
        dummy_user.id,
    )
    # deleting a group which has a member with an owned account still works
    await group_service.delete_group(user=dummy_user, group_id=dummy_group.id)


async def test_archived_group_is_read_only(
    group_service: GroupService,
    account_service: AccountService,
    transaction_service: TransactionService,
    export_import_service: ExportImportService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
    create_test_purchase: CreateTestPurchase,
    db_pool: Pool,
):
    editor, _ = await create_test_user()
    joiner, _ = await create_test_user()
    await db_pool.execute(
        "insert into group_membership (group_id, user_id, can_write) values ($1, $2, true)",
        dummy_group.id,
        editor.id,
    )
    account = await create_test_account(dummy_group.id)
    transaction = await create_test_purchase(
        group_id=dummy_group.id, value=10.0, creditor_id=account.id, debitor_shares={account.id: 1.0}
    )
    invite_id = await group_service.create_invite(
        user=dummy_user,
        group_id=dummy_group.id,
        description="",
        single_use=False,
        join_as_editor=False,
        valid_until=datetime.now() + timedelta(days=1),
    )
    invite = await group_service.get_invite(user=dummy_user, group_id=dummy_group.id, invite_id=invite_id)
    assert invite.token is not None
    new_account = NewAccount(type=AccountType.personal, name="new", description="")
    update_transaction = UpdateTransaction(
        type=transaction.type,
        name="renamed",
        description="",
        currency_identifier="EUR",
        currency_conversion_rate=1.0,
        value=10.0,
        creditor_shares={account.id: 1.0},
        debitor_shares={account.id: 1.0},
        billed_at=transaction.billed_at,
        split_mode=transaction.split_mode,
    )
    gid = dummy_group.id

    await group_service.archive_group(user=dummy_user, group_id=gid)

    # everything which changes the group is rejected, even for owners
    writes = [
        account_service.create_account(user=editor, group_id=gid, account=new_account),
        account_service.update_account(user=editor, group_id=gid, account_id=account.id, account=new_account),
        account_service.delete_account(user=editor, group_id=gid, account_id=account.id),
        transaction_service.create_transaction(
            user=editor,
            group_id=gid,
            transaction=NewTransaction.model_validate(
                update_transaction.model_dump(exclude={"changed_files", "changed_positions"})
            ),
        ),
        transaction_service.update_transaction(
            user=editor, group_id=gid, transaction_id=transaction.id, transaction=update_transaction
        ),
        transaction_service.update_transaction_positions(
            user=editor, group_id=gid, transaction_id=transaction.id, positions=[]
        ),
        transaction_service.delete_transaction(user=editor, group_id=gid, transaction_id=transaction.id),
        group_service.create_invite(
            user=editor, group_id=gid, description="", single_use=True, join_as_editor=False, valid_until=None
        ),
        group_service.delete_invite(user=editor, group_id=gid, invite_id=invite_id),
        group_service.update_member_permissions(
            user=dummy_user, group_id=gid, member_id=editor.id, can_write=False, is_owner=False
        ),
        group_service.update_member_owned_account(
            user=editor, group_id=gid, member_id=editor.id, owned_account_id=account.id
        ),
        group_service.update_group(
            user=dummy_user, group_id=gid, name="renamed", description="", add_user_account_on_join=False, terms=""
        ),
        group_service.join_group(user=joiner, invite_token=str(invite.token)),
    ]
    for write in writes:
        with pytest.raises(AccessDenied):
            await write

    # reading, exporting and leaving the group still works
    assert (await group_service.get_group(user=editor, group_id=gid)).archived
    assert len(await account_service.list_accounts(user=editor, group_id=gid)) == 1
    assert len(await transaction_service.list_transactions(user=editor, group_id=gid)) == 1
    await transaction_service.get_transaction(user=editor, group_id=gid, transaction_id=transaction.id)
    await group_service.list_members(user=editor, group_id=gid)
    await group_service.list_log(user=editor, group_id=gid)
    await export_import_service.export_group_as_json(user=editor, group_id=gid)
    await group_service.leave_group(user=editor, group_id=gid)

    # only owners can un-archive, which makes the group writable again
    await group_service.unarchive_group(user=dummy_user, group_id=gid)
    await account_service.create_account(user=dummy_user, group_id=gid, account=new_account)
    await group_service.join_group(user=joiner, invite_token=str(invite.token))


async def test_archived_group_can_be_deleted_by_its_owner(
    group_service: GroupService,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    other_user, _ = await create_test_user()
    group_id = await group_service.create_group(
        user=dummy_user,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )
    await group_service.archive_group(user=dummy_user, group_id=group_id)

    # users outside of the group still cannot delete it
    with pytest.raises(InvalidArgument):
        await group_service.delete_group(user=other_user, group_id=group_id)

    await group_service.delete_group(user=dummy_user, group_id=group_id)
    with pytest.raises(InvalidArgument):
        await group_service.get_group(user=dummy_user, group_id=group_id)


async def test_group_log_is_structured_and_paginated(
    group_service: GroupService,
    transaction_service: TransactionService,
    dummy_group: Group,
    dummy_user: User,
    create_test_account: CreateTestAccount,
    create_test_event: CreateTestEvent,
    create_test_purchase: CreateTestPurchase,
):
    account = await create_test_account(dummy_group.id)
    event = await create_test_event(dummy_group.id, {account.id: 1.0})
    transaction = await create_test_purchase(
        group_id=dummy_group.id, value=12.5, creditor_id=account.id, debitor_shares={account.id: 1.0}
    )
    await transaction_service.update_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction_id=transaction.id,
        transaction=UpdateTransaction(
            type=transaction.type,
            name="renamed",
            description="",
            currency_identifier="EUR",
            currency_conversion_rate=1.0,
            value=20.0,
            creditor_shares={account.id: 1.0},
            debitor_shares={account.id: 1.0},
            billed_at=transaction.billed_at,
            split_mode=transaction.split_mode,
        ),
    )
    await transaction_service.delete_transaction(
        user=dummy_user, group_id=dummy_group.id, transaction_id=transaction.id
    )

    logs = await group_service.list_log(user=dummy_user, group_id=dummy_group.id)
    # newest first
    assert [log.id for log in logs] == sorted((log.id for log in logs), reverse=True)
    assert all(log.username == dummy_user.username for log in logs)

    by_type = {log.type: log for log in logs}
    assert by_type["account-created"].account_id == account.id
    assert by_type["account-created"].data["name"] == account.name
    assert by_type["transaction-created"].transaction_id == transaction.id
    assert by_type["transaction-created"].data["value"] == 12.5
    assert by_type["transaction-updated"].data["name"] == "renamed"
    assert by_type["transaction-deleted"].transaction_id == transaction.id
    assert by_type["transaction-deleted"].data["name"] == "renamed"
    assert all(log.transaction_deleted for log in logs if log.transaction_id is not None)
    assert not by_type["account-created"].account_deleted
    assert by_type["event-created"].account_id == event.id
    assert by_type["event-created"].data["name"] == event.name
    assert by_type["member-joined"].affected_username == dummy_user.username

    # pagination
    first_page = await group_service.list_log(user=dummy_user, group_id=dummy_group.id, limit=2)
    assert [log.id for log in first_page] == [log.id for log in logs[:2]]
    second_page = await group_service.list_log(
        user=dummy_user, group_id=dummy_group.id, limit=2, before_id=first_page[-1].id
    )
    assert [log.id for log in second_page] == [log.id for log in logs[2:4]]

    # type filter
    filtered = await group_service.list_log(
        user=dummy_user, group_id=dummy_group.id, types=["transaction-created", "transaction-deleted"]
    )
    assert {log.type for log in filtered} == {"transaction-created", "transaction-deleted"}


async def test_group_log_member_left(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    invite_id = await group_service.create_invite(
        user=dummy_user,
        group_id=dummy_group.id,
        description="",
        single_use=False,
        join_as_editor=False,
        valid_until=datetime.now() + timedelta(days=1),
    )
    invite = await group_service.get_invite(user=dummy_user, group_id=dummy_group.id, invite_id=invite_id)
    user2, _ = await create_test_user()
    await group_service.join_group(user=user2, invite_token=invite.token)
    await group_service.leave_group(user=user2, group_id=dummy_group.id)

    logs = await group_service.list_log(user=dummy_user, group_id=dummy_group.id, types=["member-left"])
    assert len(logs) == 1
    # usernames stay resolvable after a user left the group
    assert logs[0].username == user2.username
    assert logs[0].affected_username == user2.username


async def _invite_and_join(group_service: GroupService, group_id: int, inviter: User, user: User) -> str:
    invite_id = await group_service.create_invite(
        user=inviter,
        group_id=group_id,
        description="",
        single_use=False,
        join_as_editor=True,
        valid_until=None,
    )
    invite = await group_service.get_invite(user=inviter, group_id=group_id, invite_id=invite_id)
    assert invite.token is not None
    await group_service.join_group(user=user, invite_token=invite.token)
    return invite.token


async def test_revoking_write_access_downgrades_invites_of_member(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    gid = dummy_group.id
    editor, _ = await create_test_user()
    await _invite_and_join(group_service, gid, inviter=dummy_user, user=editor)
    second_user, _ = await create_test_user()
    token = await _invite_and_join(group_service, gid, inviter=editor, user=second_user)

    await group_service.update_member_permissions(
        user=dummy_user, group_id=gid, member_id=editor.id, can_write=False, is_owner=False
    )

    # the invite does not become an editor invite again when write access is granted again
    await group_service.update_member_permissions(
        user=dummy_user, group_id=gid, member_id=editor.id, can_write=True, is_owner=False
    )
    third_user, _ = await create_test_user()
    await group_service.join_group(user=third_user, invite_token=token)
    assert not (await group_service.get_member(user=dummy_user, group_id=gid, member_id=third_user.id)).can_write

    # leaving deletes the invite, so it cannot be used to re-join either
    await group_service.leave_group(user=editor, group_id=gid)
    with pytest.raises(AccessDenied):
        await group_service.join_group(user=editor, invite_token=token)


async def test_leaving_group_deletes_invites_of_member(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    gid = dummy_group.id
    editor, _ = await create_test_user()
    await _invite_and_join(group_service, gid, inviter=dummy_user, user=editor)
    second_user, _ = await create_test_user()
    token = await _invite_and_join(group_service, gid, inviter=editor, user=second_user)
    assert (await group_service.get_member(user=dummy_user, group_id=gid, member_id=second_user.id)).can_write

    await group_service.leave_group(user=editor, group_id=gid)

    third_user, _ = await create_test_user()
    with pytest.raises(AccessDenied):
        await group_service.join_group(user=third_user, invite_token=token)
    # only the invite of the owner is left
    invites = await group_service.list_invites(user=dummy_user, group_id=gid)
    assert [invite.created_by for invite in invites] == [dummy_user.id]


async def _create_invite(
    group_service: GroupService,
    user: User,
    group_id: int,
    single_use: bool = False,
    join_as_editor: bool = False,
    valid_until: datetime | None = None,
) -> str:
    invite_id = await group_service.create_invite(
        user=user,
        group_id=group_id,
        description="",
        single_use=single_use,
        join_as_editor=join_as_editor,
        valid_until=valid_until,
    )
    invite: GroupInvite = await group_service.get_invite(user=user, group_id=group_id, invite_id=invite_id)
    assert invite.token is not None
    return invite.token


async def test_join_without_account(
    group_service: GroupService,
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    joiner, _ = await create_test_user()
    await group_service.join_group(user=joiner, invite_token=token)

    group = await group_service.get_group(user=joiner, group_id=dummy_group.id)
    assert group.owned_account_id is None
    assert await account_service.list_accounts(user=joiner, group_id=dummy_group.id) == []


async def test_join_with_existing_account(
    group_service: GroupService,
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
):
    account = await create_test_account(dummy_group.id)
    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    joiner, _ = await create_test_user()
    await group_service.join_group(user=joiner, invite_token=token, owned_account_id=account.id)

    group = await group_service.get_group(user=joiner, group_id=dummy_group.id)
    assert group.owned_account_id == account.id
    accounts = await account_service.list_accounts(user=joiner, group_id=dummy_group.id)
    assert [a.id for a in accounts] == [account.id]


async def test_join_with_taken_account_keeps_invite(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
):
    account = await create_test_account(dummy_group.id)
    await group_service.update_member_owned_account(
        user=dummy_user, group_id=dummy_group.id, member_id=dummy_user.id, owned_account_id=account.id
    )
    token = await _create_invite(group_service, dummy_user, dummy_group.id, single_use=True)
    joiner, _ = await create_test_user()
    with pytest.raises(InvalidArgument):
        await group_service.join_group(user=joiner, invite_token=token, owned_account_id=account.id)

    members = await group_service.list_members(user=dummy_user, group_id=dummy_group.id)
    assert [m.user_id for m in members] == [dummy_user.id]

    # the single use invite was not used up
    await group_service.join_group(user=joiner, invite_token=token)


async def test_join_cannot_select_an_account_taken_in_the_meantime(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
    monkeypatch: pytest.MonkeyPatch,
):
    account = await create_test_account(dummy_group.id)
    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    first, second = [(await create_test_user())[0] for _ in range(2)]
    list_selectable_accounts = group_service._list_selectable_accounts  # pylint: disable=protected-access

    async def list_before_the_first_user_joins(**kwargs):
        monkeypatch.setattr(group_service, "_list_selectable_accounts", list_selectable_accounts)
        accounts = await list_selectable_accounts(**kwargs)
        # runs in its own transaction, the list of the second user is outdated afterwards
        await group_service.join_group(user=first, invite_token=token, owned_account_id=account.id)
        return accounts

    monkeypatch.setattr(group_service, "_list_selectable_accounts", list_before_the_first_user_joins)
    with pytest.raises(InvalidArgument):
        await group_service.join_group(user=second, invite_token=token, owned_account_id=account.id)

    members = await group_service.list_members(user=dummy_user, group_id=dummy_group.id)
    assert {m.user_id: m.owned_account_id for m in members} == {dummy_user.id: None, first.id: account.id}


async def test_join_rejects_unselectable_accounts(
    group_service: GroupService,
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
    create_test_event: CreateTestEvent,
):
    account = await create_test_account(dummy_group.id)
    event = await create_test_event(dummy_group.id, {account.id: 1.0})
    deleted_account = await create_test_account(dummy_group.id)
    await account_service.delete_account(user=dummy_user, group_id=dummy_group.id, account_id=deleted_account.id)
    other_group_id = await group_service.create_group(
        user=dummy_user,
        name="other",
        description="",
        currency_identifier="EUR",
        add_user_account_on_join=False,
        terms="",
    )
    foreign_account = await create_test_account(other_group_id)

    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    joiner, _ = await create_test_user()
    for account_id in (event.id, deleted_account.id, foreign_account.id, 999_999_999):
        with pytest.raises(InvalidArgument):
            await group_service.join_group(user=joiner, invite_token=token, owned_account_id=account_id)

    preview = await group_service.preview_group(user=joiner, invite_token=token)
    assert [(a.id, a.name) for a in preview.selectable_accounts] == [(account.id, account.name)]


async def test_join_with_new_account(
    group_service: GroupService,
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    # the invite only grants read access, creating the own account is nevertheless possible
    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    joiner, _ = await create_test_user()
    await group_service.join_group(user=joiner, invite_token=token, new_account_name="  My Name ")

    group = await group_service.get_group(user=joiner, group_id=dummy_group.id)
    assert not group.can_write
    accounts = await account_service.list_accounts(user=joiner, group_id=dummy_group.id)
    assert [(a.id, a.name, a.type) for a in accounts] == [(group.owned_account_id, "My Name", "personal")]

    log = await group_service.list_log(user=joiner, group_id=dummy_group.id, types=["account-created"])
    assert [(entry.user_id, entry.account_id, entry.data["name"]) for entry in log] == [
        (joiner.id, group.owned_account_id, "My Name")
    ]


async def test_join_with_invalid_account_choice(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
):
    account = await create_test_account(dummy_group.id)
    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    joiner, _ = await create_test_user()
    with pytest.raises(InvalidArgument):
        await group_service.join_group(
            user=joiner, invite_token=token, owned_account_id=account.id, new_account_name="name"
        )
    with pytest.raises(InvalidArgument):
        await group_service.join_group(user=joiner, invite_token=token, new_account_name="  ")


async def test_preview_only_lists_accounts_for_users_with_usable_invite(
    group_service: GroupService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
):
    await create_test_account(dummy_group.id)
    joiner, _ = await create_test_user()
    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    expired_token = await _create_invite(
        group_service, dummy_user, dummy_group.id, valid_until=datetime.now() - timedelta(days=1)
    )

    assert len((await group_service.preview_group(user=joiner, invite_token=token)).selectable_accounts) == 1
    assert (await group_service.preview_group(user=None, invite_token=token)).selectable_accounts == []
    assert (await group_service.preview_group(user=joiner, invite_token=expired_token)).selectable_accounts == []

    await group_service.archive_group(user=dummy_user, group_id=dummy_group.id)
    assert (await group_service.preview_group(user=joiner, invite_token=token)).selectable_accounts == []


async def test_join_without_choice_respects_group_setting(
    group_service: GroupService, account_service: AccountService, dummy_user: User, create_test_user: CreateTestUser
):
    group_id = await group_service.create_group(
        user=dummy_user, name="g", description="", currency_identifier="EUR", add_user_account_on_join=True, terms=""
    )
    token = await _create_invite(group_service, dummy_user, group_id)
    joiner, _ = await create_test_user()
    await group_service.join_group(user=joiner, invite_token=token)

    group = await group_service.get_group(user=joiner, group_id=group_id)
    accounts = await account_service.list_accounts(user=joiner, group_id=group_id)
    assert [a.name for a in accounts if a.id == group.owned_account_id] == [joiner.username]

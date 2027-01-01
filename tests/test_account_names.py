# pylint: disable=redefined-outer-name
import json
from datetime import date

import pytest
from sftkit.database import Pool
from sftkit.error import InvalidArgument

from abrechnung.application.accounts import AccountService
from abrechnung.application.export_import import ExportImportService
from abrechnung.application.groups import GroupService
from abrechnung.domain.accounts import AccountType, NewAccount
from abrechnung.domain.groups import Group
from abrechnung.domain.users import User

from .conftest import CreateTestEvent, CreateTestUser
from .test_groups import _create_invite


def _personal(name: str, description: str = "") -> NewAccount:
    return NewAccount(type=AccountType.personal, name=name, description=description)


async def test_personal_account_names_are_unique(
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
    create_test_event: CreateTestEvent,
):
    async def create(account: NewAccount) -> int:
        return await account_service.create_account(user=dummy_user, group_id=dummy_group.id, account=account)

    async def update(account_id: int, account: NewAccount):
        await account_service.update_account(
            user=dummy_user, group_id=dummy_group.id, account_id=account_id, account=account
        )

    anna = await create(_personal("Anna"))
    ben = await create(_personal("Ben"))
    with pytest.raises(InvalidArgument):
        await create(_personal("  aNNa "))
    with pytest.raises(InvalidArgument):
        await update(ben, _personal("anna"))
    # keeping or re-capitalizing the own name is fine
    await update(anna, _personal("ANNA", description="changed"))

    # clearing accounts are not restricted
    event = await create_test_event(dummy_group.id, {anna: 1.0})
    renamed_event = NewAccount(
        type=AccountType.clearing, name="Anna", date_info=date.today(), clearing_shares={anna: 1.0}
    )
    await update(event.id, renamed_event)
    other_event = await create_test_event(dummy_group.id, {anna: 1.0})
    await create(_personal(other_event.name))

    # the names of deleted accounts are free again
    await account_service.delete_account(user=dummy_user, group_id=dummy_group.id, account_id=ben)
    await create(_personal("Ben"))


async def test_existing_duplicate_names_can_still_be_edited(
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
    db_pool: Pool,
):
    first = await account_service.create_account(user=dummy_user, group_id=dummy_group.id, account=_personal("Anna"))
    second = await account_service.create_account(user=dummy_user, group_id=dummy_group.id, account=_personal("Ben"))
    # duplicates which were created before names had to be unique
    await db_pool.execute("update account_history set name = 'Anna' where id = $1", second)

    for account_id in (first, second):
        await account_service.update_account(
            user=dummy_user,
            group_id=dummy_group.id,
            account_id=account_id,
            account=_personal("Anna", description="changed"),
        )


async def test_join_cannot_create_an_account_with_a_name_taken_in_the_meantime(
    group_service: GroupService,
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    monkeypatch: pytest.MonkeyPatch,
):
    token = await _create_invite(group_service, dummy_user, dummy_group.id)
    joiner, _ = await create_test_user()
    check_name_is_available = AccountService._check_name_is_available  # pylint: disable=protected-access

    async def check_before_the_name_is_taken(**kwargs):
        monkeypatch.setattr(AccountService, "_check_name_is_available", staticmethod(check_name_is_available))
        await check_name_is_available(**kwargs)
        # runs in its own transaction, the check of the joining user is outdated afterwards
        await account_service.create_account(user=dummy_user, group_id=dummy_group.id, account=_personal("Anna"))

    monkeypatch.setattr(AccountService, "_check_name_is_available", staticmethod(check_before_the_name_is_taken))
    with pytest.raises(InvalidArgument):
        await group_service.join_group(user=joiner, invite_token=token, new_account_name="Anna")

    accounts = await account_service.list_accounts(user=dummy_user, group_id=dummy_group.id)
    assert [account.name for account in accounts] == ["Anna"]


@pytest.mark.parametrize("claimed", [True, False])
async def test_join_cannot_create_a_duplicate_account(
    claimed: bool,
    group_service: GroupService,
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
):
    account_id = await account_service.create_account(
        user=dummy_user, group_id=dummy_group.id, account=_personal("Anna")
    )
    if claimed:
        await group_service.update_member_owned_account(
            user=dummy_user, group_id=dummy_group.id, member_id=dummy_user.id, owned_account_id=account_id
        )
    token = await _create_invite(group_service, dummy_user, dummy_group.id, single_use=True)
    joiner, _ = await create_test_user()
    with pytest.raises(InvalidArgument):
        await group_service.join_group(user=joiner, invite_token=token, new_account_name=" anna ")

    members = await group_service.list_members(user=dummy_user, group_id=dummy_group.id)
    assert [m.user_id for m in members] == [dummy_user.id]
    # the single use invite was not used up
    await group_service.join_group(user=joiner, invite_token=token, new_account_name="Anna B.")


async def test_import_renames_duplicate_account_names(
    export_import_service: ExportImportService,
    account_service: AccountService,
    dummy_group: Group,
    dummy_user: User,
):
    await account_service.create_account(user=dummy_user, group_id=dummy_group.id, account=_personal("Anna"))
    dump = (await export_import_service.export_group_as_json(user=dummy_user, group_id=dummy_group.id)).model_dump(
        mode="json"
    )
    names = ["Anna", "anna ", "Anna (2)"]
    template = dump["personal_accounts"][0]
    dump["personal_accounts"] = [{**template, "id": i, "name": name} for i, name in enumerate(names, start=1)]

    group_id, account_mapping = await export_import_service.import_group_from_json(
        user=dummy_user, group_json_dump=json.dumps(dump)
    )

    accounts = await account_service.list_accounts(user=dummy_user, group_id=group_id)
    names_by_id = {account.id: account.name for account in accounts}
    assert [names_by_id[account_mapping[i]] for i in (1, 2, 3)] == ["Anna", "anna (3)", "Anna (2)"]

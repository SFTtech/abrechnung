# pylint: disable=missing-kwoa,unexpected-keyword-arg
import secrets
from datetime import date, datetime

import pytest
from asyncpg import Pool
from sftkit.error import InvalidArgument

from abrechnung.application.accounts import AccountService
from abrechnung.application.groups import GroupService
from abrechnung.application.transactions import TransactionService
from abrechnung.domain.accounts import AccountType, NewAccount
from abrechnung.domain.groups import Group
from abrechnung.domain.transactions import (
    NewTransaction,
    NewTransactionPosition,
    SplitMode,
    Transaction,
    TransactionPosition,
    TransactionType,
    UpdateTransaction,
)
from abrechnung.domain.users import User

from .conftest import CreateTestAccount, CreateTestPurchase, CreateTestUser


async def test_list_transactions(
    transaction_service: TransactionService,
    dummy_group: Group,
    dummy_user: User,
    create_test_account: CreateTestAccount,
    create_test_purchase: CreateTestPurchase,
):
    account = await create_test_account(group_id=dummy_group.id)
    transaction1 = await create_test_purchase(
        group_id=dummy_group.id,
        value=122.22,
        creditor_id=account.id,
        debitor_shares={account.id: 1.0},
    )
    transaction2 = await create_test_purchase(
        group_id=dummy_group.id,
        value=122.22,
        creditor_id=account.id,
        debitor_shares={account.id: 1.0},
    )
    transactions = await transaction_service.list_transactions(user=dummy_user, group_id=dummy_group.id)
    assert len(transactions) == 2
    assert {transaction1.id, transaction2.id} == set([e.id for e in transactions])

    transaction3 = await create_test_purchase(
        group_id=dummy_group.id,
        value=100,
        creditor_id=account.id,
        debitor_shares={account.id: 1.0},
    )

    # check that the list endpoint without parameters returns all objects
    transactions = await transaction_service.list_transactions(user=dummy_user, group_id=dummy_group.id)
    assert len(transactions) == 3

    transactions = await transaction_service.list_transactions(
        user=dummy_user, group_id=dummy_group.id, min_last_changed=datetime.now()
    )
    assert len(transactions) == 0

    transactions = await transaction_service.list_transactions(
        user=dummy_user,
        group_id=dummy_group.id,
        min_last_changed=datetime.now(),
        additional_transactions=[transaction3.id],
    )
    assert len(transactions) == 1


async def test_update_transaction(
    transaction_service: TransactionService,
    dummy_group: Group,
    dummy_user: User,
    create_test_account: CreateTestAccount,
):
    account1 = await create_test_account(group_id=dummy_group.id)
    account2 = await create_test_account(group_id=dummy_group.id)
    transaction_id = await transaction_service.create_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction=UpdateTransaction(
            type=TransactionType.purchase,
            name="name123",
            description="description123",
            currency_identifier="EUR",
            tags=[],
            billed_at=date.today(),
            currency_conversion_rate=1,
            value=122.22,
            creditor_shares={account1.id: 1.0},
            debitor_shares={account2.id: 1.0},
            split_mode=SplitMode.shares,
        ),
    )
    await transaction_service.update_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction_id=transaction_id,
        transaction=UpdateTransaction(
            type=TransactionType.purchase,
            value=200.0,
            name="some name",
            description="some description",
            billed_at=date.today(),
            currency_identifier="USD",
            currency_conversion_rate=2.0,
            tags=[],
            creditor_shares={account2.id: 1.0},
            debitor_shares={account1.id: 1.0},
            split_mode=SplitMode.shares,
        ),
    )

    t: Transaction = await transaction_service.get_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction_id=transaction_id,
    )
    assert t.value == 200.0
    assert t.description == "some description"
    assert t.currency_identifier == "USD"
    assert t.currency_conversion_rate == 2.0

    await transaction_service.update_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction_id=transaction_id,
        transaction=UpdateTransaction(
            type=TransactionType.purchase,
            value=100.0,
            name="fiibaar",
            description="foobar",
            billed_at=date.today(),
            currency_identifier="EUR",
            currency_conversion_rate=1.0,
            tags=[],
            creditor_shares={account2.id: 1.0},
            debitor_shares={account1.id: 1.0},
            split_mode=SplitMode.shares,
        ),
    )
    t = await transaction_service.get_transaction(
        user=dummy_user, group_id=dummy_group.id, transaction_id=transaction_id
    )
    assert t.value == 100.0
    assert t.description == "foobar"
    assert t.currency_identifier == "EUR"
    assert t.currency_conversion_rate == 1.0


async def test_account_deletion(
    account_service: AccountService,
    transaction_service: TransactionService,
    dummy_group: Group,
    dummy_user: User,
    create_test_account: CreateTestAccount,
):
    account1 = await create_test_account(
        group_id=dummy_group.id,
    )
    account2 = await create_test_account(
        group_id=dummy_group.id,
    )
    account3 = await create_test_account(
        group_id=dummy_group.id,
    )
    transaction_id = await transaction_service.create_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction=NewTransaction(
            type=TransactionType.purchase,
            name="name123",
            description="description123",
            currency_identifier="EUR",
            billed_at=date.today(),
            currency_conversion_rate=1,
            tags=[],
            value=122.22,
            debitor_shares={account2.id: 1.0},
            creditor_shares={account3.id: 1.0},
            split_mode=SplitMode.shares,
        ),
    )

    # we can delete the account when nothing depends on it
    await account_service.delete_account(user=dummy_user, group_id=dummy_group.id, account_id=account1.id)

    # the account has been deleted, we should not be able to add more shares to it
    with pytest.raises(Exception):
        await transaction_service.update_transaction(
            user=dummy_user,
            group_id=dummy_group.id,
            transaction_id=transaction_id,
            transaction=UpdateTransaction(
                type=TransactionType.purchase,
                value=200.0,
                name="name123",
                description="description123",
                billed_at=date.today(),
                currency_identifier="USD",
                currency_conversion_rate=2.0,
                tags=[],
                creditor_shares={account1.id: 1.0},
                debitor_shares={account2.id: 1.0},
                split_mode=SplitMode.shares,
            ),
        )

    with pytest.raises(Exception):
        await account_service.delete_account(user=dummy_user, group_id=dummy_group.id, account_id=account2.id)

    await transaction_service.update_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction_id=transaction_id,
        transaction=UpdateTransaction(
            type=TransactionType.purchase,
            value=200.0,
            name="name123",
            description="description123",
            billed_at=date.today(),
            currency_identifier="EUR",
            currency_conversion_rate=1.0,
            tags=[],
            creditor_shares={account3.id: 1.0},
            debitor_shares={account3.id: 1.0},
            split_mode=SplitMode.shares,
        ),
    )
    # we should not be able to delete this account as changes depend on it
    await account_service.delete_account(user=dummy_user, group_id=dummy_group.id, account_id=account2.id)


async def test_purchase_items(
    transaction_service: TransactionService,
    dummy_group: Group,
    dummy_user: User,
    create_test_account: CreateTestAccount,
):
    account1 = await create_test_account(
        group_id=dummy_group.id,
    )
    account2 = await create_test_account(
        group_id=dummy_group.id,
    )
    transaction_id = await transaction_service.create_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction=NewTransaction(
            type=TransactionType.purchase,
            name="name123",
            description="description123",
            currency_identifier="EUR",
            billed_at=date.today(),
            currency_conversion_rate=1,
            tags=[],
            value=122.22,
            debitor_shares={account1.id: 1.0},
            creditor_shares={account2.id: 1.0},
            split_mode=SplitMode.shares,
            new_positions=[
                NewTransactionPosition(
                    name="carrots",
                    price=12.22,
                    communist_shares=1,
                    usages={},
                )
            ],
        ),
    )
    t = await transaction_service.get_transaction(
        user=dummy_user, group_id=dummy_group.id, transaction_id=transaction_id
    )
    assert t.positions is not None
    assert len(t.positions) == 1
    position_id = t.positions[0].id
    await transaction_service.update_transaction(
        user=dummy_user,
        group_id=dummy_group.id,
        transaction_id=transaction_id,
        transaction=UpdateTransaction(
            type=TransactionType.purchase,
            name="name123",
            description="description123",
            currency_identifier="EUR",
            billed_at=date.today(),
            currency_conversion_rate=1,
            tags=[],
            value=122.22,
            debitor_shares={account1.id: 1.0},
            creditor_shares={account2.id: 1.0},
            split_mode=SplitMode.shares,
            changed_positions=[
                TransactionPosition(
                    id=position_id,
                    name="carrots",
                    price=12.22,
                    communist_shares=1,
                    usages={account2.id: 1.0},
                    deleted=False,
                )
            ],
        ),
    )

    t = await transaction_service.get_transaction(
        user=dummy_user, group_id=dummy_group.id, transaction_id=transaction_id
    )
    assert t.positions is not None
    assert len(t.positions) == 1
    assert account2.id in t.positions[0].usages


async def test_transactions_and_accounts_are_scoped_to_the_requested_group(
    group_service: GroupService,
    account_service: AccountService,
    transaction_service: TransactionService,
    dummy_group: Group,
    dummy_user: User,
    create_test_user: CreateTestUser,
    create_test_account: CreateTestAccount,
    create_test_purchase: CreateTestPurchase,
    db_pool: Pool,
):
    """a user who can write in two groups must not be able to address one group's objects via the other group"""
    other_user, _ = await create_test_user()
    await db_pool.execute(
        "insert into group_membership (group_id, user_id, can_write) values ($1, $2, true)",
        dummy_group.id,
        other_user.id,
    )
    other_group_id = await group_service.create_group(
        user=other_user,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )
    account = await create_test_account(dummy_group.id)
    transaction = await create_test_purchase(
        group_id=dummy_group.id, value=10.0, creditor_id=account.id, debitor_shares={account.id: 1.0}
    )
    update = UpdateTransaction(
        type=transaction.type,
        name="leaked name",
        description="",
        currency_identifier="EUR",
        currency_conversion_rate=1.0,
        value=10.0,
        creditor_shares={account.id: 1.0},
        debitor_shares={account.id: 1.0},
        billed_at=transaction.billed_at,
        split_mode=transaction.split_mode,
    )
    account_update = NewAccount(type=AccountType.personal, name="renamed", description="")

    with pytest.raises(InvalidArgument):
        await transaction_service.get_transaction(
            user=other_user, group_id=other_group_id, transaction_id=transaction.id
        )
    with pytest.raises(InvalidArgument):
        await transaction_service.get_transaction_history(
            user=other_user, group_id=other_group_id, transaction_id=transaction.id
        )
    with pytest.raises(InvalidArgument):
        await transaction_service.update_transaction(
            user=other_user, group_id=other_group_id, transaction_id=transaction.id, transaction=update
        )
    with pytest.raises(InvalidArgument):
        await transaction_service.update_transaction_positions(
            user=other_user, group_id=other_group_id, transaction_id=transaction.id, positions=[]
        )
    with pytest.raises(InvalidArgument):
        await transaction_service.delete_transaction(
            user=other_user, group_id=other_group_id, transaction_id=transaction.id
        )
    with pytest.raises(InvalidArgument):
        await account_service.get_account(user=other_user, group_id=other_group_id, account_id=account.id)
    with pytest.raises(InvalidArgument):
        await account_service.update_account(
            user=other_user, group_id=other_group_id, account_id=account.id, account=account_update
        )
    with pytest.raises(InvalidArgument):
        await account_service.delete_account(user=other_user, group_id=other_group_id, account_id=account.id)

    # nothing leaked into the other group's log and the objects are untouched
    assert await group_service.list_log(user=other_user, group_id=other_group_id, types=["transaction-updated"]) == []
    unchanged = await transaction_service.get_transaction(
        user=dummy_user, group_id=dummy_group.id, transaction_id=transaction.id
    )
    assert unchanged.name == transaction.name

    # the same calls work when addressing the correct group
    await transaction_service.update_transaction(
        user=other_user, group_id=dummy_group.id, transaction_id=transaction.id, transaction=update
    )
    await account_service.update_account(
        user=other_user, group_id=dummy_group.id, account_id=account.id, account=account_update
    )


async def test_group_last_changed_is_not_touched_without_membership(
    group_service: GroupService,
    account_service: AccountService,
    dummy_group: Group,
    create_test_user: CreateTestUser,
    db_pool: Pool,
):
    outsider, _ = await create_test_user()
    outsider_group_id = await group_service.create_group(
        user=outsider,
        name=secrets.token_hex(16),
        description="description",
        currency_identifier="EUR",
        terms="terms",
        add_user_account_on_join=False,
    )
    own_account_id = await account_service.create_account(
        user=outsider,
        group_id=outsider_group_id,
        account=NewAccount(type=AccountType.personal, name="acc", description=""),
    )
    last_changed = await db_pool.fetchval("select last_changed from grp where id = $1", dummy_group.id)

    # addressing a group the user is not a member of must not touch that group
    with pytest.raises(InvalidArgument):
        await account_service.update_account(
            user=outsider,
            group_id=dummy_group.id,
            account_id=own_account_id,
            account=NewAccount(type=AccountType.personal, name="renamed", description=""),
        )
    with pytest.raises(InvalidArgument):
        await account_service.delete_account(user=outsider, group_id=dummy_group.id, account_id=own_account_id)

    assert await db_pool.fetchval("select last_changed from grp where id = $1", dummy_group.id) == last_changed


async def test_positions_of_other_transactions_cannot_be_modified(
    transaction_service: TransactionService,
    dummy_group: Group,
    dummy_user: User,
    create_test_account: CreateTestAccount,
    create_test_purchase: CreateTestPurchase,
):
    account = await create_test_account(group_id=dummy_group.id)
    position = NewTransactionPosition(name="position", price=10.0, communist_shares=1.0, usages={})
    victim = await create_test_purchase(
        group_id=dummy_group.id,
        value=10.0,
        creditor_id=account.id,
        debitor_shares={account.id: 1.0},
        positions=[position],
    )
    other = await create_test_purchase(
        group_id=dummy_group.id, value=10.0, creditor_id=account.id, debitor_shares={account.id: 1.0}
    )
    foreign_position = TransactionPosition(
        id=victim.positions[0].id, name="changed", price=99.0, communist_shares=1.0, usages={}, deleted=True
    )

    with pytest.raises(InvalidArgument):
        await transaction_service.update_transaction_positions(
            user=dummy_user, group_id=dummy_group.id, transaction_id=other.id, positions=[foreign_position]
        )
    with pytest.raises(InvalidArgument):
        await transaction_service.update_transaction(
            user=dummy_user,
            group_id=dummy_group.id,
            transaction_id=other.id,
            transaction=UpdateTransaction(
                type=other.type,
                name=other.name,
                description="",
                currency_identifier="EUR",
                currency_conversion_rate=1.0,
                value=10.0,
                creditor_shares={account.id: 1.0},
                debitor_shares={account.id: 1.0},
                billed_at=other.billed_at,
                split_mode=other.split_mode,
                changed_positions=[foreign_position],
            ),
        )
    with pytest.raises(InvalidArgument):
        await transaction_service.update_transaction_positions(
            user=dummy_user,
            group_id=dummy_group.id,
            transaction_id=other.id,
            positions=[foreign_position.model_copy(update={"id": 999_999_999})],
        )

    unchanged = await transaction_service.get_transaction(
        user=dummy_user, group_id=dummy_group.id, transaction_id=victim.id
    )
    assert unchanged.positions == victim.positions

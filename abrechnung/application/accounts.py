from typing import Optional, Union

import asyncpg
from sftkit.database import Connection
from sftkit.error import AccessDenied, InvalidArgument
from sftkit.service import Service, with_db_connection, with_db_transaction

from abrechnung.config import Config
from abrechnung.core.auth import create_group_log
from abrechnung.core.decorators import (
    requires_group_permissions,
    with_group_last_changed_update,
)
from abrechnung.domain.accounts import (
    Account,
    AccountType,
    ClearingAccount,
    NewAccount,
    PersonalAccount,
)
from abrechnung.domain.groups import GroupMember
from abrechnung.domain.users import User

from .common import _get_or_create_tag_ids


def _account_log_type(action: str, account_type: str) -> str:
    """accounts and events (clearing accounts) are logged as separate types"""
    return f"{'event' if account_type == AccountType.clearing.value else 'account'}-{action}"


def normalize_account_name(name: str) -> str:
    """names which only differ in case or surrounding whitespace count as the same"""
    return name.strip().casefold()


class AccountService(Service[Config]):
    @staticmethod
    async def _commit_revision(conn: asyncpg.Connection, revision_id: int):
        """Touches a revision to have all associated constraints run"""
        await conn.execute("update account_revision set created_at = now() where id = $1", revision_id)

    @staticmethod
    async def _create_revision(conn: asyncpg.Connection, user: User, account_id: int) -> int:
        # create a new account revision
        revision_id = await conn.fetchval(
            "insert into account_revision (user_id, account_id, created_at) values ($1, $2, null) returning id",
            user.id,
            account_id,
        )
        return revision_id

    @staticmethod
    async def _check_account_permissions(
        conn: asyncpg.Connection,
        user: User,
        group_id: int,
        account_id: int,
        can_write: bool = False,
        account_type: Optional[Union[str, list[str]]] = None,
    ) -> str:
        """checks that the account exists in the given group and the user may access it, returns the account type"""
        result = await conn.fetchrow(
            "select a.type, can_write, is_owner "
            "from group_membership gm join account a on gm.group_id = a.group_id and gm.user_id = $1 "
            "where a.id = $2 and a.group_id = $3",
            user.id,
            account_id,
            group_id,
        )
        if not result:
            raise InvalidArgument("account not found")

        if can_write and not (result["can_write"] or result["is_owner"]):
            raise AccessDenied("user does not have write permissions")

        if account_type:
            type_check = [account_type] if isinstance(account_type, str) else account_type
            if result["type"] not in type_check:
                raise InvalidArgument(
                    f"Transaction type {result['type']} does not match the expected type {type_check}"
                )

        return result["type"]

    @staticmethod
    async def _check_account_exists(conn: asyncpg.Connection, group_id: int, account_id: int) -> int:
        acc = await conn.fetchval(
            "select account_id from account_state_valid_at() where group_id = $1 and account_id = $2 and not deleted",
            group_id,
            account_id,
        )
        if not acc:
            raise InvalidArgument(f"Account with id {account_id}")

        return True

    @staticmethod
    async def _check_name_is_available(
        conn: Connection, group_id: int, name: str, account_id: int | None = None
    ) -> None:
        """names of personal accounts are unique within a group, clearing accounts are not restricted"""
        rows = await conn.fetch(
            "select account_id, name from account_state_valid_at() where group_id = $1 and type = $2 and not deleted",
            group_id,
            AccountType.personal.value,
        )
        normalized = normalize_account_name(name)
        if any(row["account_id"] != account_id and normalize_account_name(row["name"]) == normalized for row in rows):
            raise InvalidArgument(f'An account named "{name.strip()}" already exists in this group')

    @with_db_transaction
    @requires_group_permissions()
    async def list_accounts(self, *, conn: Connection, user: User, group_id: int) -> list[Account]:
        rows = await conn.fetch(
            "select * from full_account_state_valid_at(now()) where group_id = $1",
            group_id,
        )
        return [
            (
                ClearingAccount.model_validate(dict(row))
                if row["type"] == AccountType.clearing.value
                else PersonalAccount.model_validate(dict(row))
            )
            for row in rows
        ]

    @with_db_connection
    @requires_group_permissions()
    async def get_account(self, *, conn: Connection, user: User, group_id: int, account_id: int) -> Account:
        await self._check_account_permissions(conn=conn, user=user, group_id=group_id, account_id=account_id)
        row = await conn.fetchrow(
            "select * from full_account_state_valid_at(now()) where group_id = $1 and id = $2",
            group_id,
            account_id,
        )
        if row["type"] == AccountType.clearing.value:
            return ClearingAccount.model_validate(dict(row))
        return PersonalAccount.model_validate(dict(row))

    @staticmethod
    async def _add_tags_to_revision(
        *,
        conn: asyncpg.Connection,
        account_id: int,
        revision_id: int,
        tag_ids: list[int],
    ):
        if len(tag_ids) <= 0:
            return
        for tag_id in tag_ids:
            await conn.execute(
                "insert into account_to_tag (account_id, revision_id, tag_id) values ($1, $2, $3)",
                account_id,
                revision_id,
                tag_id,
            )

    @with_db_transaction
    @requires_group_permissions(requires_write=True)
    @with_group_last_changed_update
    async def create_account(
        self,
        *,
        conn: Connection,
        user: User,
        group_id: int,
        account: NewAccount,
        group_membership: GroupMember,
    ) -> int:
        return await self.insert_account(conn=conn, user=user, group_id=group_id, account=account)

    @classmethod
    async def insert_account(cls, *, conn: Connection, user: User, group_id: int, account: NewAccount) -> int:
        """creates an account without checking the permissions of the user, which is up to the caller"""
        if account.clearing_shares and account.type != AccountType.clearing:
            raise InvalidArgument(
                f"'{account.type.value}' accounts cannot have associated settlement distribution shares"
            )

        if account.type == AccountType.personal:
            await cls._check_name_is_available(conn=conn, group_id=group_id, name=account.name)

        account_id = await conn.fetchval(
            "insert into account (group_id, type) values ($1, $2) returning id",
            group_id,
            account.type.value,
        )

        revision_id = await cls._create_revision(conn, user, account_id)
        await conn.execute(
            "insert into account_history (id, revision_id, name, description, date_info) values ($1, $2, $3, $4, $5)",
            account_id,
            revision_id,
            account.name,
            account.description,
            account.date_info,
        )

        tag_ids = await _get_or_create_tag_ids(conn=conn, group_id=group_id, tags=account.tags)
        await cls._add_tags_to_revision(conn=conn, account_id=account_id, revision_id=revision_id, tag_ids=tag_ids)

        if account.clearing_shares and account.type == AccountType.clearing:
            # TODO: make this more efficient
            for share_account_id, value in account.clearing_shares.items():
                if value == 0:
                    continue
                await cls._check_account_exists(conn, group_id, share_account_id)
                await conn.execute(
                    "insert into clearing_account_share (account_id, revision_id, share_account_id, shares) "
                    "values ($1, $2, $3, $4)",
                    account_id,
                    revision_id,
                    share_account_id,
                    value,
                )

        await create_group_log(
            conn=conn,
            group_id=group_id,
            user=user,
            type=_account_log_type("created", account.type.value),
            account_id=account_id,
            data={"name": account.name, "type": account.type.value},
        )
        await cls._commit_revision(conn=conn, revision_id=revision_id)
        return account_id

    @with_db_transaction
    @requires_group_permissions(requires_write=True)
    @with_group_last_changed_update
    async def update_account(
        self,
        *,
        conn: Connection,
        user: User,
        group_id: int,
        account_id: int,
        account: NewAccount,
    ):
        account_type = await self._check_account_permissions(
            conn=conn, user=user, group_id=group_id, account_id=account_id, can_write=True
        )
        if account.clearing_shares and account_type != AccountType.clearing.value:
            raise InvalidArgument(f"'{account_type}' accounts cannot have associated settlement distribution shares")

        if account_type == AccountType.personal.value:
            current = await conn.fetchrow(
                "select name, deleted from account_state_valid_at() where account_id = $1", account_id
            )
            # accounts which already share a name can still be edited as long as they keep it
            if current["deleted"] or normalize_account_name(current["name"]) != normalize_account_name(account.name):
                await self._check_name_is_available(
                    conn=conn, group_id=group_id, name=account.name, account_id=account_id
                )

        revision_id = await self._create_revision(conn=conn, user=user, account_id=account_id)

        await conn.execute(
            "insert into account_history (id, revision_id, name, description, date_info) values ($1, $2, $3, $4, $5) ",
            account_id,
            revision_id,
            account.name,
            account.description,
            account.date_info,
        )
        tag_ids = await _get_or_create_tag_ids(conn=conn, group_id=group_id, tags=account.tags)
        await self._add_tags_to_revision(conn=conn, account_id=account_id, revision_id=revision_id, tag_ids=tag_ids)

        if account.clearing_shares and account_type == AccountType.clearing.value:
            # TODO: make this more efficient
            for share_account_id, value in account.clearing_shares.items():
                if value == 0:
                    continue
                await self._check_account_exists(conn, group_id, share_account_id)
                await conn.execute(
                    "insert into clearing_account_share (account_id, revision_id, share_account_id, shares) "
                    "values ($1, $2, $3, $4)",
                    account_id,
                    revision_id,
                    share_account_id,
                    value,
                )

        await create_group_log(
            conn=conn,
            group_id=group_id,
            user=user,
            type=_account_log_type("updated", account_type),
            account_id=account_id,
            data={"name": account.name, "type": account_type},
        )
        await self._commit_revision(conn=conn, revision_id=revision_id)

    @with_db_transaction
    @requires_group_permissions(requires_write=True)
    @with_group_last_changed_update
    async def delete_account(
        self,
        *,
        conn: Connection,
        user: User,
        group_id: int,
        account_id: int,
    ):
        account_type = await self._check_account_permissions(
            conn=conn, user=user, group_id=group_id, account_id=account_id, can_write=True
        )
        row = await conn.fetchrow(
            "select id from account where id = $1",
            account_id,
        )
        if row is None:
            raise InvalidArgument("Account does not exist")

        # TODO: FIXME move this check into the database

        has_shares = await conn.fetchval(
            "select exists (select from transaction_state_valid_at() t "
            "where not deleted and $1 = any(involved_accounts))",
            account_id,
        )

        has_clearing_shares = await conn.fetchval(
            "select exists(select from account_state_valid_at() a where not deleted and $1 = any(involved_accounts))",
            account_id,
        )

        has_usages = await conn.fetchval(
            "select 1 "
            "from transaction_position_state_valid_at() p "
            "join transaction t on t.id = p.transaction_id "
            "where not p.deleted and $1 = any(p.involved_accounts)",
            account_id,
        )

        if has_shares or has_usages:
            raise InvalidArgument("Cannot delete an account that is references by a transaction")

        if has_clearing_shares:
            raise InvalidArgument("Cannot delete an account that is references by a clearing account")

        row = await conn.fetchrow(
            "select name, revision_id, deleted from account_state_valid_at() where account_id = $1",
            account_id,
        )
        if row is None:
            raise InvalidArgument("Cannot delete an account without any committed changes")

        if row["deleted"]:
            raise InvalidArgument("Cannot delete an already deleted account")

        has_clearing_shares = await conn.fetchval(
            "select exists (select from account_state_valid_at() p where not p.deleted and $1 = any(p.involved_accounts))",
            account_id,
        )

        if has_clearing_shares:
            raise InvalidArgument("Cannot delete an account that is references by another clearing account")

        await conn.execute(
            "update group_membership set owned_account_id = null where group_id = $1 and owned_account_id = $2",
            group_id,
            account_id,
        )

        revision_id = await self._create_revision(conn=conn, user=user, account_id=account_id)
        await conn.execute(
            "insert into account_history (id, revision_id, name, description, date_info, deleted) "
            "select $1, $2, name, description, date_info, true "
            "from account_history ah where ah.id = $1 and ah.revision_id = $3 ",
            account_id,
            revision_id,
            row["revision_id"],
        )

        await create_group_log(
            conn=conn,
            group_id=group_id,
            user=user,
            type=_account_log_type("deleted", account_type),
            account_id=account_id,
            data={"name": row["name"]},
        )
        await self._commit_revision(conn=conn, revision_id=revision_id)

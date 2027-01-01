from datetime import datetime, timedelta

from sftkit.database import Connection
from sftkit.error import AccessDenied, InvalidArgument
from sftkit.service import Service, with_db_connection, with_db_transaction

from abrechnung.application.accounts import AccountService
from abrechnung.config import Config
from abrechnung.core.auth import create_group_log
from abrechnung.core.decorators import (
    requires_group_permissions,
    with_group_last_changed_update,
)
from abrechnung.domain.accounts import AccountType, NewAccount
from abrechnung.domain.groups import (
    Group,
    GroupInvite,
    GroupLog,
    GroupMember,
    GroupPreview,
    SelectableAccount,
)
from abrechnung.domain.users import User
from abrechnung.util import timed_cache


class GroupService(Service[Config]):
    @with_db_transaction
    async def create_group(
        self,
        *,
        conn: Connection,
        user: User,
        name: str,
        description: str,
        currency_identifier: str,
        add_user_account_on_join: bool,
        terms: str,
    ) -> int:
        if user.is_guest_user:
            raise AccessDenied("guest users are not allowed to create new groups")

        group_id = await conn.fetchval(
            "insert into grp (name, description, currency_identifier, terms, add_user_account_on_join, created_by) "
            "values ($1, $2, $3, $4, $5, $6) returning id",
            name,
            description,
            currency_identifier,
            terms,
            add_user_account_on_join,
            user.id,
        )
        await conn.execute(
            "insert into group_membership (user_id, group_id, is_owner, can_write, description) "
            "values ($1, $2, $3, $4, $5)",
            user.id,
            group_id,
            True,
            True,
            "group founder",
        )

        if add_user_account_on_join:
            await AccountService.insert_account(
                conn=conn,
                user=user,
                group_id=group_id,
                account=NewAccount(type=AccountType.personal, name=user.username),
            )

        await create_group_log(conn=conn, group_id=group_id, user=user, type="group-created")
        await create_group_log(
            conn=conn,
            group_id=group_id,
            user=user,
            type="member-joined",
            affected_user_id=user.id,
        )

        return group_id

    @with_db_transaction
    @requires_group_permissions(requires_write=True)
    async def create_invite(
        self,
        *,
        conn: Connection,
        user: User,
        group_id: int,
        description: str,
        single_use: bool,
        join_as_editor: bool,
        valid_until: datetime | None,
    ) -> int:
        if user.is_guest_user:
            raise AccessDenied("guest users are not allowed to create group invites")

        await create_group_log(conn=conn, group_id=group_id, user=user, type="invite-created")
        return await conn.fetchval(
            "insert into group_invite(group_id, description, created_by, valid_until, single_use, join_as_editor)"
            " values ($1, $2, $3, $4, $5, $6) returning id",
            group_id,
            description,
            user.id,
            valid_until,
            single_use,
            join_as_editor,
        )

    @with_db_transaction
    @requires_group_permissions(requires_write=True)
    async def delete_invite(
        self,
        *,
        conn: Connection,
        user: User,
        group_id: int,
        invite_id: int,
    ):
        deleted_id = await conn.fetchval(
            "delete from group_invite where id = $1 and group_id = $2 returning id",
            invite_id,
            group_id,
        )
        if not deleted_id:
            raise InvalidArgument("No invite with the given id exists")
        await create_group_log(conn=conn, group_id=group_id, user=user, type="invite-deleted")

    async def _list_selectable_accounts(self, conn: Connection, group_id: int) -> list[SelectableAccount]:
        """personal accounts which do not belong to a group member yet"""
        return await conn.fetch_many(
            SelectableAccount,
            "select a.account_id as id, a.name from account_state_valid_at() a "
            "where a.group_id = $1 and a.type = $2 and not a.deleted "
            "and not exists (select from group_membership gm where gm.owned_account_id = a.account_id) "
            "order by lower(a.name), a.account_id",
            group_id,
            AccountType.personal.value,
        )

    async def _fetch_invite(self, conn: Connection, invite_token: str):
        return await conn.fetchrow(
            "select gi.id, gi.group_id, gi.created_by, gi.single_use, gi.join_as_editor, gi.description, "
            "gi.valid_until, coalesce(gi.valid_until <= now(), false) as is_expired, grp.archived as is_archived, "
            "grp.add_user_account_on_join "
            "from group_invite gi join grp on grp.id = gi.group_id "
            "where gi.token = $1",
            invite_token,
        )

    @with_db_transaction
    async def join_group(
        self,
        *,
        conn: Connection,
        user: User,
        invite_token: str,
        owned_account_id: int | None = None,
        new_account_name: str | None = None,
    ) -> int:
        """
        Joins a group, optionally selecting an existing account or creating a new one as the user's own account.
        """
        if owned_account_id is not None and new_account_name is not None:
            raise InvalidArgument("Cannot select an existing account and create a new one at the same time")

        if new_account_name is not None:
            new_account_name = new_account_name.strip()
            if not new_account_name:
                raise InvalidArgument("The account name must not be empty")

        invite = await self._fetch_invite(conn=conn, invite_token=invite_token)
        if not invite or invite["is_expired"]:
            raise AccessDenied("Invalid invite token")

        if invite["is_archived"]:
            raise AccessDenied("group is archived")

        user_is_already_member = await conn.fetchval(
            "select exists (select user_id from group_membership where user_id = $1 and group_id = $2)",
            user.id,
            invite["group_id"],
        )
        if user_is_already_member:
            raise InvalidArgument("User is already a member of this group")

        if invite["add_user_account_on_join"] and owned_account_id is None and new_account_name is None:
            new_account_name = user.username

        if owned_account_id is not None:
            selectable_accounts = await self._list_selectable_accounts(conn=conn, group_id=invite["group_id"])
            if owned_account_id not in {account.id for account in selectable_accounts}:
                raise InvalidArgument("The selected account is not available anymore, please choose another one")

        await conn.execute(
            "insert into group_membership (user_id, group_id, invited_by, can_write, is_owner, owned_account_id) "
            "values ($1, $2, $3, $4, false, $5)",
            user.id,
            invite["group_id"],
            invite["created_by"],
            invite["join_as_editor"],
            owned_account_id,
        )

        await create_group_log(
            conn=conn,
            group_id=invite["group_id"],
            user=user,
            type="member-joined",
            affected_user_id=user.id,
        )

        if new_account_name is not None:
            # read-only members may create this one account as well
            new_account_id = await AccountService.insert_account(
                conn=conn,
                user=user,
                group_id=invite["group_id"],
                account=NewAccount(type=AccountType.personal, name=new_account_name),
            )
            await conn.execute(
                "update group_membership set owned_account_id = $3 where group_id = $1 and user_id = $2",
                invite["group_id"],
                user.id,
                new_account_id,
            )
            await conn.execute("update grp set last_changed = now() where id = $1", invite["group_id"])

        if invite["single_use"]:
            await conn.execute("delete from group_invite where id = $1", invite["id"])
        return invite["group_id"]

    @with_db_transaction
    async def list_groups(self, *, conn: Connection, user: User) -> list[Group]:
        return await conn.fetch_many(
            Group,
            "select g.*, gm.is_owner, gm.can_write, gm.owned_account_id from grp as g join group_membership gm on g.id = gm.group_id "
            "where gm.user_id = $1",
            user.id,
        )

    @with_db_transaction
    @requires_group_permissions()
    async def get_group(self, *, conn: Connection, user: User, group_id: int) -> Group:
        return await conn.fetch_one(
            Group,
            "select g.*, gm.is_owner, gm.can_write, gm.owned_account_id from grp as g join group_membership gm on g.id = gm.group_id "
            "where g.id = $1 and gm.user_id = $2",
            group_id,
            user.id,
        )

    @with_db_transaction
    @requires_group_permissions(requires_owner=True)
    @with_group_last_changed_update
    async def update_group(
        self,
        *,
        conn: Connection,
        user: User,
        group_id: int,
        name: str,
        description: str,
        add_user_account_on_join: bool,
        terms: str,
    ):
        await conn.execute(
            "update grp set name = $2, description = $3, terms = $4, add_user_account_on_join = $5 where grp.id = $1",
            group_id,
            name,
            description,
            terms,
            add_user_account_on_join,
        )
        await create_group_log(conn=conn, group_id=group_id, user=user, type="group-updated", data={"name": name})

    @with_db_transaction
    @requires_group_permissions(requires_write=True)
    async def update_member_permissions(
        self,
        *,
        conn: Connection,
        user: User,
        group_membership: GroupMember,
        group_id: int,
        member_id: int,
        can_write: bool,
        is_owner: bool,
    ):
        if user.id == member_id:
            raise InvalidArgument("group members cannot modify their own privileges")

        # not possible to have an owner without can_write
        can_write = can_write if not is_owner else True

        membership = await conn.fetchrow(
            "select is_owner, can_write from group_membership where group_id = $1 and user_id = $2",
            group_id,
            member_id,
        )
        if membership is None:
            raise InvalidArgument(f"member with id {member_id} does not exist")

        if membership["is_owner"] == is_owner and membership["can_write"] == can_write:  # no changes
            return

        if is_owner and not group_membership.is_owner:
            raise AccessDenied("group members cannot promote others to owner without being an owner")

        if membership["is_owner"]:
            raise AccessDenied("group owners cannot be demoted by other group members")

        if is_owner:
            await create_group_log(
                conn=conn,
                group_id=group_id,
                user=user,
                type="owner-granted",
                affected_user_id=member_id,
            )
        elif can_write:
            if membership["is_owner"]:
                await create_group_log(
                    conn=conn,
                    group_id=group_id,
                    user=user,
                    type="owner-revoked",
                    affected_user_id=member_id,
                )
            else:
                await create_group_log(
                    conn=conn,
                    group_id=group_id,
                    user=user,
                    type="write-granted",
                    affected_user_id=member_id,
                )
        else:
            if membership["is_owner"]:
                await create_group_log(
                    conn=conn,
                    group_id=group_id,
                    user=user,
                    type="owner-revoked",
                    affected_user_id=member_id,
                )
            await create_group_log(
                conn=conn,
                group_id=group_id,
                user=user,
                type="write-revoked",
                affected_user_id=member_id,
            )

        await conn.execute(
            "update group_membership gm set can_write = $3, is_owner = $4 where gm.user_id = $1 and gm.group_id = $2",
            member_id,
            group_id,
            can_write,
            is_owner,
        )

        if not can_write:
            # otherwise the invites would grant write access again once the member regains it
            await conn.execute(
                "update group_invite set join_as_editor = false where group_id = $1 and created_by = $2",
                group_id,
                member_id,
            )

    @with_db_transaction
    @requires_group_permissions(allow_archived=False)
    async def update_member_owned_account(
        self,
        *,
        conn: Connection,
        user: User,
        group_membership: GroupMember,
        group_id: int,
        member_id: int,
        owned_account_id: int | None,
    ):
        if user.id != member_id and not group_membership.is_owner:
            raise InvalidArgument("Only group owners can change the owned accounts for members other than themselves")

        membership = await conn.fetchrow(
            "select owned_account_id from group_membership where group_id = $1 and user_id = $2",
            group_id,
            member_id,
        )
        if membership is None:
            raise InvalidArgument(f"member with id {member_id} does not exist")

        if membership["owned_account_id"] == owned_account_id:  # no changes
            return

        if owned_account_id is not None:
            account_in_group = await conn.fetchval(
                "select account_id from account_state_valid_at() where group_id = $1 and account_id = $2 and not deleted",
                group_id,
                owned_account_id,
            )
            if account_in_group is None:
                raise InvalidArgument(f"account with id {owned_account_id} does not exist in this group")

        await conn.execute(
            "update group_membership gm set owned_account_id = $3 where gm.user_id = $1 and gm.group_id = $2",
            member_id,
            group_id,
            owned_account_id,
        )

    @with_db_transaction
    @requires_group_permissions(requires_owner=True, allow_archived=True)
    async def delete_group(self, *, conn: Connection, user: User, group_id: int):
        n_members = await conn.fetchval(
            "select count(user_id) from group_membership gm where gm.group_id = $1",
            group_id,
        )
        if n_members != 1:
            raise InvalidArgument("Can only delete a group when you are the last member")

        await conn.execute("delete from grp where id = $1", group_id)

    @with_db_transaction
    @requires_group_permissions()
    async def leave_group(self, *, conn: Connection, user: User, group_id: int):
        n_members = await conn.fetchval(
            "select count(user_id) from group_membership gm where gm.group_id = $1",
            group_id,
        )
        if n_members == 1:  # our user is the last member -> delete the group, membership will be cascaded
            await conn.execute("delete from grp where id = $1", group_id)
        else:
            await conn.execute(
                "delete from group_membership gm where gm.group_id = $1 and gm.user_id = $2",
                group_id,
                user.id,
            )
            await conn.execute(
                "delete from group_invite where group_id = $1 and created_by = $2",
                group_id,
                user.id,
            )
            await create_group_log(
                conn=conn, group_id=group_id, user=user, type="member-left", affected_user_id=user.id
            )

    @with_db_transaction
    async def preview_group(self, *, conn: Connection, user: User | None, invite_token: str) -> GroupPreview:
        invite = await self._fetch_invite(conn=conn, invite_token=invite_token)
        if not invite:
            raise AccessDenied("invalid invite token to preview group")

        group = await conn.fetchrow(
            "select id, name, description, terms, currency_identifier, created_at from grp where id = $1",
            invite["group_id"],
        )

        is_already_member = False
        selectable_accounts: list[SelectableAccount] = []
        if user:
            is_already_member = await conn.fetchval(
                "select exists(select from group_membership where group_id = $1 and user_id = $2)", group["id"], user.id
            )
            if not invite["is_expired"] and not invite["is_archived"]:
                selectable_accounts = await self._list_selectable_accounts(conn=conn, group_id=group["id"])

        return GroupPreview.model_validate(
            {
                **group,
                "invite_description": invite["description"],
                "invite_valid_until": invite["valid_until"],
                "invite_single_use": invite["single_use"],
                "is_already_member": is_already_member,
                "selectable_accounts": selectable_accounts,
            }
        )

    @with_db_transaction
    @requires_group_permissions()
    async def list_invites(self, *, conn: Connection, user: User, group_id: int) -> list[GroupInvite]:
        return await conn.fetch_many(
            GroupInvite,
            "select id, case when created_by = $1 then token::text else null end as token, description, created_by, "
            "valid_until, single_use, join_as_editor "
            "from group_invite gi "
            "where gi.group_id = $2",
            user.id,
            group_id,
        )

    @with_db_transaction
    @requires_group_permissions()
    async def get_invite(self, *, conn: Connection, user: User, group_id: int, invite_id: int) -> GroupInvite:
        return await conn.fetch_one(
            GroupInvite,
            "select id, case when created_by = $1 then token::text else null end as token, description, created_by, "
            "valid_until, single_use, join_as_editor "
            "from group_invite gi "
            "where gi.group_id = $2 and id = $3",
            user.id,
            group_id,
            invite_id,
        )

    @with_db_transaction
    @requires_group_permissions()
    async def list_members(self, *, conn: Connection, user: User, group_id: int) -> list[GroupMember]:
        return await conn.fetch_many(
            GroupMember,
            "select usr.id as user_id, usr.username, gm.is_owner, gm.can_write, gm.description, "
            "gm.invited_by, gm.joined_at, gm.owned_account_id "
            "from usr "
            "join group_membership gm on gm.user_id = usr.id "
            "where gm.group_id = $1",
            group_id,
        )

    @with_db_transaction
    @requires_group_permissions()
    async def get_member(self, *, conn: Connection, user: User, group_id: int, member_id: int) -> GroupMember:
        return await conn.fetch_one(
            GroupMember,
            "select usr.id as user_id, usr.username, gm.is_owner, gm.can_write, gm.description, "
            "gm.invited_by, gm.joined_at, gm.owned_account_id "
            "from usr "
            "join group_membership gm on gm.user_id = usr.id "
            "where gm.group_id = $1 and gm.user_id = $2",
            group_id,
            member_id,
        )

    @with_db_transaction
    @requires_group_permissions()
    async def list_log(
        self,
        *,
        conn: Connection,
        user: User,
        group_id: int,
        before_id: int | None = None,
        limit: int = 50,
        types: list[str] | None = None,
    ) -> list[GroupLog]:
        """Returns the group log, newest entries first. Use the id of the last returned entry as `before_id` to fetch the next page."""
        return await conn.fetch_many(
            GroupLog,
            "select gl.id, gl.user_id, u.username, gl.logged_at, gl.type, gl.message, gl.affected, "
            "   au.username as affected_username, gl.transaction_id, gl.account_id, gl.data, "
            "   coalesce(th.deleted, false) as transaction_deleted, coalesce(ah.deleted, false) as account_deleted "
            "from group_log gl "
            "join usr u on u.id = gl.user_id "
            "left join usr au on au.id = gl.affected "
            "left join lateral ("
            "   select h.deleted from transaction_history h "
            "   join transaction_revision r on r.id = h.revision_id "
            "   where h.id = gl.transaction_id order by r.created_at desc, r.id desc limit 1"
            ") th on true "
            "left join lateral ("
            "   select h.deleted from account_history h "
            "   join account_revision r on r.id = h.revision_id "
            "   where h.id = gl.account_id order by r.created_at desc, r.id desc limit 1"
            ") ah on true "
            "where gl.group_id = $1 "
            "   and ($2::bigint is null or gl.id < $2) "
            "   and ($3::text[] is null or gl.type = any($3)) "
            "order by gl.id desc "
            "limit $4",
            group_id,
            before_id,
            types,
            limit,
        )

    @with_db_transaction
    @requires_group_permissions(requires_owner=True)
    @with_group_last_changed_update
    async def archive_group(self, *, conn: Connection, user: User, group_id: int):
        await conn.execute(
            "update grp set archived = true where id = $1",
            group_id,
        )

    @with_db_transaction
    @requires_group_permissions(requires_owner=True, allow_archived=True)
    @with_group_last_changed_update
    async def unarchive_group(self, *, conn: Connection, user: User, group_id: int):
        await conn.execute(
            "update grp set archived = false where id = $1",
            group_id,
        )

    @with_db_connection
    @timed_cache(timedelta(minutes=5))
    async def total_number_of_groups(self, conn: Connection):
        return await conn.fetchval("select count(*) from grp")

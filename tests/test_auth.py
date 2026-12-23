# pylint: disable=attribute-defined-outside-init,missing-kwoa
import secrets
import uuid
from datetime import datetime, timedelta

import pytest
from asyncpg import Pool
from sftkit.error import AccessDenied, InvalidArgument, Unauthorized

from abrechnung.application.groups import GroupService
from abrechnung.application.users import UserService
from abrechnung.domain.groups import Group
from abrechnung.domain.users import User

from .conftest import TEST_CONFIG, CreateTestUser


async def test_register_with_email_confirmation(user_service: UserService, db_pool: Pool):
    username = secrets.token_hex(16)
    user_id = await user_service.register_user(
        username=username,
        email=f"{secrets.token_hex(16)}@something.com",
        password="asdf1234",
    )
    assert user_id is not None
    user = await user_service.get_user(user_id=user_id)
    assert user.pending
    with pytest.raises(InvalidArgument):
        await user_service.login_user(username=username, password="asdf1234", session_name="dummy session")

    registration_token = await db_pool.fetchval(
        "select token from pending_registration where user_id = $1 limit 1", user.id
    )
    await user_service.confirm_registration(token=str(registration_token))
    await user_service.login_user(username=username, password="asdf1234", session_name="dummy session")


async def test_register_without_email_confirmation(db_pool: Pool):
    config = TEST_CONFIG.model_copy(deep=True)
    config.registration.require_email_confirmation = False
    user_service = UserService(db_pool, config=config)

    username = secrets.token_hex(16)
    user_id = await user_service.register_user(
        username=username,
        email=f"{secrets.token_hex(16)}@something.com",
        password="asdf1234",
    )
    assert user_id is not None
    user = await user_service.get_user(user_id=user_id)
    assert not user.pending
    uid, _, _ = await user_service.login_user(username=username, password="asdf1234", session_name="dummy session")
    assert user_id == uid


async def test_register_guest_user(group_service: GroupService, db_pool: Pool, dummy_group: Group, dummy_user: User):
    config = TEST_CONFIG.model_copy(deep=True)
    config.registration.allow_guest_users = True
    config.registration.valid_email_domains = ["stusta.de"]
    user_service = UserService(db_pool, config=config)

    invite_token_id = await group_service.create_invite(
        user=dummy_user,
        group_id=dummy_group.id,
        description="foo",
        single_use=False,
        join_as_editor=False,
        valid_until=datetime.now() + timedelta(hours=1),
    )
    assert invite_token_id is not None
    invites = await group_service.list_invites(user=dummy_user, group_id=dummy_group.id)
    assert len(invites) == 1
    invite_token = invites[0].token

    username1 = secrets.token_hex(16)
    user_id = await user_service.register_user(
        username=username1,
        email=f"{username1}@something.com",
        password="asdf1234",
        invite_token=invite_token,
    )
    assert user_id is not None
    guest_user = await user_service.get_user(user_id=user_id)
    assert guest_user.is_guest_user

    with pytest.raises(InvalidArgument):  # email confirmation required
        await user_service.login_user(username=username1, password="asdf1234", session_name="dummy session")

    confirmation_token = await db_pool.fetchval("select token from pending_registration where user_id = $1", user_id)
    await user_service.confirm_registration(token=str(confirmation_token))
    uid, _, _ = await user_service.login_user(username=username1, password="asdf1234", session_name="dummy session")
    assert user_id == uid

    username2 = secrets.token_hex(16)
    user_id = await user_service.register_user(
        username=username2,
        email=f"{username2}@stusta.de",
        password="asdf1234",
        invite_token=invite_token,
    )
    assert user_id is not None
    non_guest_user = await user_service.get_user(user_id=user_id)
    assert not non_guest_user.is_guest_user
    with pytest.raises(InvalidArgument):  # email confirmation required
        await user_service.login_user(username=username2, password="asdf1234", session_name="dummy session")

    confirmation_token = await db_pool.fetchval("select token from pending_registration where user_id = $1", user_id)
    await user_service.confirm_registration(token=str(confirmation_token))
    uid, _, _ = await user_service.login_user(username=username2, password="asdf1234", session_name="dummy session")
    assert user_id == uid

    with pytest.raises(AccessDenied):
        await user_service.register_user(
            username=secrets.token_hex(16),
            email=f"{secrets.token_hex(16)}@something.com",
            password="asdf1234",
        )


async def test_change_email(user_service: UserService, db_pool: Pool, create_test_user: CreateTestUser):
    user, pw = await create_test_user()
    new_email = f"{secrets.token_hex(16)}@something.com"
    await user_service.request_email_change(user=user, email=new_email, password=pw)

    confirmation_token = await db_pool.fetchval(
        "select token from pending_email_change where user_id = $1 limit 1", user.id
    )
    await user_service.confirm_email_change(token=str(confirmation_token))
    updated_user = await user_service.get_user(user_id=user.id)
    assert updated_user.email == new_email


async def test_change_password(user_service: UserService, create_test_user: CreateTestUser):
    user, pw = await create_test_user()
    new_password = secrets.token_hex(16)

    await user_service.change_password(user=user, old_password=pw, new_password=new_password)

    await user_service.login_user(username=user.username, password=new_password, session_name=secrets.token_hex(16))


async def test_password_recovery(user_service: UserService, db_pool: Pool, create_test_user: CreateTestUser):
    user, _ = await create_test_user()
    new_password = secrets.token_hex(16)

    await user_service.request_password_recovery(email=user.email)

    confirmation_token = await db_pool.fetchval(
        "select token from pending_password_recovery where user_id = $1 limit 1", user.id
    )
    await user_service.confirm_password_recovery(token=str(confirmation_token), new_password=new_password)

    await user_service.login_user(username=user.username, password=new_password, session_name=secrets.token_hex(16))


async def test_confirm_unknown_tokens_are_rejected(user_service: UserService):
    unknown_token = str(uuid.uuid4())
    with pytest.raises(AccessDenied):
        await user_service.confirm_registration(token=unknown_token)
    with pytest.raises(AccessDenied):
        await user_service.confirm_email_change(token=unknown_token)
    with pytest.raises(AccessDenied):
        await user_service.confirm_password_recovery(token=unknown_token, new_password="new-password")


async def test_logged_out_token_is_rejected_even_if_other_sessions_expire(
    user_service: UserService, db_pool: Pool, create_test_user: CreateTestUser
):
    user1, password1 = await create_test_user()
    user2, password2 = await create_test_user()
    _, session_id1, token1 = await user_service.login_user(
        username=user1.username, password=password1, session_name="session 1"
    )
    _, session_id2, _ = await user_service.login_user(
        username=user2.username, password=password2, session_name="session 2"
    )
    assert (await user_service.get_user_from_token(token=token1)).id == user1.id

    await user_service.logout_user(user=user1, session_id=session_id1)
    # a session of another user with an expiry date must not make revoked tokens valid again
    await db_pool.execute("update session set valid_until = now() + interval '1 day' where id = $1", session_id2)
    try:
        with pytest.raises(Unauthorized):
            await user_service.get_user_from_token(token=token1)
    finally:
        await db_pool.execute("update session set valid_until = null where id = $1", session_id2)


async def test_expired_session_token_is_rejected(
    user_service: UserService, db_pool: Pool, create_test_user: CreateTestUser
):
    user, password = await create_test_user()
    _, session_id, token = await user_service.login_user(
        username=user.username, password=password, session_name="session"
    )

    await db_pool.execute("update session set valid_until = now() + interval '1 day' where id = $1", session_id)
    assert (await user_service.get_user_from_token(token=token)).id == user.id

    await db_pool.execute("update session set valid_until = now() - interval '1 minute' where id = $1", session_id)
    with pytest.raises(Unauthorized):
        await user_service.get_user_from_token(token=token)


async def test_token_of_deleted_user_is_rejected(
    user_service: UserService, db_pool: Pool, create_test_user: CreateTestUser
):
    user, password = await create_test_user()
    _, _, token = await user_service.login_user(username=user.username, password=password, session_name="session")
    assert (await user_service.get_user_from_token(token=token)).id == user.id

    await db_pool.execute("update usr set deleted = true where id = $1", user.id)
    with pytest.raises(Unauthorized):
        await user_service.get_user_from_token(token=token)


async def test_password_recovery_for_unknown_email_does_not_reveal_anything(user_service: UserService, db_pool: Pool):
    n_pending = await db_pool.fetchval("select count(*) from pending_password_recovery")
    await user_service.request_password_recovery(email=f"{secrets.token_hex(16)}@something.com")
    assert await db_pool.fetchval("select count(*) from pending_password_recovery") == n_pending


async def test_login_with_unknown_user_fails(user_service: UserService):
    with pytest.raises(InvalidArgument):
        await user_service.login_user(username=secrets.token_hex(16), password="asdf1234", session_name="session")


async def test_change_email_to_taken_address_is_rejected(
    user_service: UserService, db_pool: Pool, create_test_user: CreateTestUser
):
    user1, pw1 = await create_test_user()
    user2, _ = await create_test_user()

    with pytest.raises(InvalidArgument):
        await user_service.request_email_change(user=user1, email=user2.email, password=pw1)

    # the address becomes taken between the request and the confirmation
    new_email = f"{secrets.token_hex(16)}@something.com"
    await user_service.request_email_change(user=user1, email=new_email, password=pw1)
    await db_pool.execute("update usr set email = $2 where id = $1", user2.id, new_email)
    confirmation_token = await db_pool.fetchval(
        "select token from pending_email_change where user_id = $1 limit 1", user1.id
    )
    with pytest.raises(InvalidArgument):
        await user_service.confirm_email_change(token=str(confirmation_token))
    assert (await user_service.get_user(user_id=user1.id)).email == user1.email
    await db_pool.execute("delete from pending_email_change where user_id = $1", user1.id)


async def test_change_email_respects_allowed_domains(db_pool: Pool, create_test_user: CreateTestUser):
    config = TEST_CONFIG.model_copy(deep=True)
    config.registration.valid_email_domains = ["something.com"]
    user_service = UserService(db_pool, config=config)
    user, pw = await create_test_user()

    with pytest.raises(AccessDenied):
        await user_service.request_email_change(user=user, email=f"{secrets.token_hex(16)}@elsewhere.org", password=pw)
    await user_service.request_email_change(user=user, email=f"{secrets.token_hex(16)}@something.com", password=pw)
    await db_pool.execute("delete from pending_email_change where user_id = $1", user.id)


async def test_register_with_differently_cased_email_domain_is_rejected(
    user_service: UserService, create_test_user: CreateTestUser
):
    user, _ = await create_test_user()
    local_part, domain = user.email.split("@")

    with pytest.raises(InvalidArgument):
        await user_service.register_user(
            username=secrets.token_hex(16), email=f"{local_part}@{domain.upper()}", password="asdf1234"
        )

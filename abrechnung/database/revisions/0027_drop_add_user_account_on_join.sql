-- migration: ef2121e3
-- requires: eebfc6e4
alter table grp drop column add_user_account_on_join;

-- members can only own personal accounts ...
update group_membership gm
set owned_account_id = null
from account a
where gm.owned_account_id = a.id
  and a.type <> 'personal';

-- ... and every account belongs to at most one of them. Shared accounts stay with the member who joined first.
update group_membership gm
set owned_account_id = null
where exists (
    select from group_membership other
    where other.owned_account_id = gm.owned_account_id
      and (other.joined_at, other.user_id) < (gm.joined_at, gm.user_id)
);

alter table group_membership add constraint group_membership_owned_account_id_key unique (owned_account_id);

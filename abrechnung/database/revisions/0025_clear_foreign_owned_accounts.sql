-- migration: a3f1c7d2
-- requires: 632547fd

-- the owned account of a member could be set to an account of a different group,
-- which blocked the deletion of that group. Remove all such references ...
update group_membership gm
set owned_account_id = null
from account a
where gm.owned_account_id = a.id
  and a.group_id <> gm.group_id;

-- ... and make the database enforce that the owned account belongs to the membership's group.
-- The foreign key is only checked while owned_account_id is not null (MATCH SIMPLE).
alter table account add constraint account_id_group_id_key unique (id, group_id);
alter table group_membership drop constraint group_membership_owned_account_id_fkey;
alter table group_membership add constraint group_membership_owned_account_fkey
    foreign key (owned_account_id, group_id) references account (id, group_id);

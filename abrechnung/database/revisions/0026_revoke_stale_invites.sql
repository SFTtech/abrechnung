-- migration: eebfc6e4
-- requires: a3f1c7d2

-- invites stayed usable as before after their creator left the group or lost write access,
-- which allowed re-gaining write access. Clean up all such invites.
delete from group_invite gi
where not exists (
    select from group_membership gm where gm.group_id = gi.group_id and gm.user_id = gi.created_by
);

update group_invite gi
set join_as_editor = false
from group_membership gm
where gm.group_id = gi.group_id and gm.user_id = gi.created_by and not (gm.can_write or gm.is_owner);

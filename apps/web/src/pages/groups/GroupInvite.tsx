import { MobilePaper } from "@/components/style";
import { Loading } from "@abrechnung/components";
import { api } from "@/core/api";
import { useTitle } from "@/core/utils";
import { useFormatDatetime } from "@/hooks";
import { GroupPreview, stringifyError } from "@abrechnung/api";
import { Alert, Box, Button, Stack, Typography } from "@mui/material";
import React, { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams } from "react-router";
import { useAppDispatch, useAppSelector } from "@/store";
import { fetchGroups, selectProfile } from "@abrechnung/redux";
import { AccountChoiceInput, accountChoiceToPayload, resolveAccountChoice } from "./accountChoice";
import { JoinAccountSelect } from "./JoinAccountSelect";

export const GroupInvite: React.FC = () => {
    const { t } = useTranslation();
    const dispatch = useAppDispatch();
    const [group, setGroup] = useState<GroupPreview | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [joinError, setJoinError] = useState<string | null>(null);
    const [isJoining, setIsJoining] = useState(false);
    const [accountInput, setAccountInput] = useState<AccountChoiceInput>({});
    const username = useAppSelector(selectProfile)?.username ?? "";
    const { inviteToken } = useParams();
    const navigate = useNavigate();
    const formatDatetime = useFormatDatetime();

    useTitle(t("groups.join.tabTitle"));

    const loadPreview = useCallback(() => {
        if (!inviteToken) {
            return Promise.resolve();
        }
        return api.client.groups
            .previewGroup({ requestBody: { invite_token: inviteToken, logged_in_user_token: api.getAccessToken() } })
            .then((res) => {
                if (res.is_already_member) {
                    navigate(`/groups/${res.id}`);
                } else {
                    setGroup(res);
                }
                setError(null);
            })
            .catch((err) => {
                setError(stringifyError(err));
                setGroup(null);
            });
    }, [inviteToken, navigate]);

    useEffect(() => {
        void loadPreview();
    }, [loadPreview]);

    const choice = resolveAccountChoice(accountInput, group?.selectable_accounts ?? [], username);
    const joinAccountPayload = accountChoiceToPayload(choice);

    const join = async () => {
        if (!inviteToken || joinAccountPayload == null) {
            return;
        }
        setIsJoining(true);
        setJoinError(null);
        try {
            await api.client.groups.joinGroup({ requestBody: { invite_token: inviteToken, ...joinAccountPayload } });
            navigate("/");
            dispatch(fetchGroups({ api }));
        } catch (err) {
            setJoinError(stringifyError(err));
            // the selected account might have been taken by someone else in the meantime
            await loadPreview();
        } finally {
            setIsJoining(false);
        }
    };

    const details = [
        { label: t("common.createdAt"), value: group && formatDatetime(group.created_at, "date") },
        { label: t("groups.join.invitationDescription"), value: group?.invite_description },
        {
            label: t("groups.join.invitationValidUntil"),
            value: group?.invite_valid_until && formatDatetime(group.invite_valid_until, "full"),
        },
    ].filter(({ value }) => value);

    return (
        <MobilePaper>
            {error !== null ? (
                <Alert severity="error">{error}</Alert>
            ) : group === null ? (
                <Loading />
            ) : (
                <Stack spacing={3} sx={{ maxWidth: 600, marginX: "auto", paddingY: 2 }}>
                    <div>
                        <Typography variant="h5" sx={{ overflowWrap: "anywhere" }}>
                            {t("groups.join.youHaveBeenInvited", "", { group })}
                        </Typography>
                        {group.description && (
                            <Typography sx={{ marginTop: 1, overflowWrap: "anywhere" }}>{group.description}</Typography>
                        )}
                        <Box sx={{ marginTop: 1, color: "text.secondary" }}>
                            {details.map(({ label, value }) => (
                                <Typography key={label} variant="body2" sx={{ overflowWrap: "anywhere" }}>
                                    {label}: {value}
                                </Typography>
                            ))}
                            {group.invite_single_use && (
                                <Typography variant="body2">{t("groups.join.invitationSingleUse")}</Typography>
                            )}
                        </Box>
                    </div>
                    <JoinAccountSelect
                        accounts={group.selectable_accounts}
                        choice={choice}
                        onChange={(update) => setAccountInput((prev) => ({ ...prev, ...update }))}
                    />
                    {joinError !== null && <Alert severity="error">{joinError}</Alert>}
                    <Button
                        variant="contained"
                        size="large"
                        fullWidth
                        onClick={join}
                        disabled={isJoining || joinAccountPayload == null}
                    >
                        {t("groups.join.join")}
                    </Button>
                </Stack>
            )}
        </MobilePaper>
    );
};

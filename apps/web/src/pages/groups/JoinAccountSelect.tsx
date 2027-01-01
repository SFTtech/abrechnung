import { SelectableAccount } from "@abrechnung/api";
import { Box, FormControl, FormControlLabel, FormLabel, Radio, RadioGroup, TextField, Typography } from "@mui/material";
import * as React from "react";
import { useTranslation } from "react-i18next";
import { AccountChoice, AccountChoiceInput, AccountSelection } from "./accountChoice";

interface AccountOptionProps {
    value: AccountSelection;
    label: string;
    selected: boolean;
    children?: React.ReactNode;
}

const AccountOption: React.FC<AccountOptionProps> = ({ value, label, selected, children }) => (
    <Box
        sx={{
            border: 1,
            borderColor: selected ? "primary.main" : "divider",
            borderRadius: 1,
            "&:hover": { borderColor: selected ? "primary.main" : "text.secondary" },
        }}
    >
        <FormControlLabel
            value={value}
            control={<Radio />}
            label={label}
            sx={{
                display: "flex",
                margin: 0,
                padding: 0.5,
                "& .MuiFormControlLabel-label": { flexGrow: 1, minWidth: 0, overflowWrap: "anywhere" },
            }}
        />
        {children}
    </Box>
);

interface Props {
    accounts: SelectableAccount[];
    choice: AccountChoice;
    onChange: (update: AccountChoiceInput) => void;
}

export const JoinAccountSelect: React.FC<Props> = ({ accounts, choice, onChange }) => {
    const { t } = useTranslation();
    const { selection, newAccountName, isNewAccountNameTaken } = choice;

    const handleChange = (value: string) => {
        onChange({ selection: value === "new" || value === "none" ? value : Number(value) });
    };

    return (
        <FormControl fullWidth>
            <FormLabel id="join-account-label" sx={{ typography: "h6", color: "text.primary" }}>
                {t("groups.join.whichAccountIsYou")}
            </FormLabel>
            <Typography variant="body2" sx={{ color: "text.secondary", marginBottom: 2 }}>
                {t("groups.join.whichAccountIsYouHelp")}
            </Typography>
            <RadioGroup
                aria-labelledby="join-account-label"
                value={selection ?? ""}
                onChange={(_, value) => handleChange(value)}
                sx={{ gap: 1, flexWrap: "nowrap" }}
            >
                {accounts.map((account) => (
                    <AccountOption
                        key={account.id}
                        value={account.id}
                        label={account.name}
                        selected={selection === account.id}
                    />
                ))}
                <AccountOption value="new" label={t("groups.join.newAccount")} selected={selection === "new"}>
                    {selection === "new" && (
                        <Box sx={{ paddingLeft: 6, paddingRight: 2, paddingBottom: 2 }}>
                            <TextField
                                fullWidth
                                size="small"
                                variant="standard"
                                label={t("groups.join.newAccountName")}
                                value={newAccountName}
                                onChange={(evt) => onChange({ newAccountName: evt.target.value })}
                                error={isNewAccountNameTaken}
                                helperText={isNewAccountNameTaken ? t("groups.join.accountNameTaken") : undefined}
                            />
                        </Box>
                    )}
                </AccountOption>
                <AccountOption value="none" label={t("groups.join.noAccount")} selected={selection === "none"} />
            </RadioGroup>
        </FormControl>
    );
};

import { JoinGroupPayload, SelectableAccount } from "@abrechnung/api";

/** an existing account is represented by its id */
export type AccountSelection = number | "new" | "none";

/** what the user entered so far, everything left undefined falls back to a default */
export interface AccountChoiceInput {
    selection?: AccountSelection;
    newAccountName?: string;
}

export interface AccountChoice {
    selection: AccountSelection | null;
    newAccountName: string;
}

/**
 * Combines the user input with the defaults: an account named like the user is preselected. Without such an account the
 * user has to decide, unless there are no accounts to select from, in which case creating a new one is preselected.
 */
export const resolveAccountChoice = (
    input: AccountChoiceInput,
    accounts: SelectableAccount[],
    username: string
): AccountChoice => {
    const newAccountName = input.newAccountName ?? username;
    const { selection } = input;
    // the selected account can vanish from the list if someone else takes it
    if (selection != null && (typeof selection === "string" || accounts.some((account) => account.id === selection))) {
        return { selection, newAccountName };
    }
    if (accounts.length === 0) {
        return { selection: "new", newAccountName };
    }
    const normalizedUsername = username.trim().toLowerCase();
    const matchingAccount = accounts.find((account) => account.name.trim().toLowerCase() === normalizedUsername);
    return { selection: matchingAccount?.id ?? null, newAccountName };
};

/** returns null as long as the choice is incomplete */
export const accountChoiceToPayload = ({
    selection,
    newAccountName,
}: AccountChoice): Omit<JoinGroupPayload, "invite_token"> | null => {
    if (selection == null) {
        return null;
    }
    if (selection === "none") {
        return {};
    }
    if (selection === "new") {
        const name = newAccountName.trim();
        return name !== "" ? { new_account_name: name } : null;
    }
    return { owned_account_id: selection };
};

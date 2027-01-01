import { describe, expect, it } from "vite-plus/test";
import { accountChoiceToPayload, resolveAccountChoice } from "./accountChoice";

const accounts = [
    { id: 1, name: "Anna" },
    { id: 2, name: "Ben" },
];

describe("resolveAccountChoice", () => {
    it("preselects the account named like the user, ignoring case", () => {
        expect(resolveAccountChoice({}, accounts, "ben")).toMatchObject({ selection: 2 });
    });

    it("preselects nothing without a matching account", () => {
        const choice = resolveAccountChoice({}, accounts, "carla");
        expect(choice.selection).toBeNull();
        expect(accountChoiceToPayload(choice)).toBeNull();
    });

    it("preselects a new account named like the user if there are no accounts", () => {
        const choice = resolveAccountChoice({}, [], "carla");
        expect(accountChoiceToPayload(choice)).toEqual({ new_account_name: "carla" });
    });

    it("prefers the user input over the defaults", () => {
        const choice = resolveAccountChoice({ selection: 1 }, accounts, "ben");
        expect(accountChoiceToPayload(choice)).toEqual({ owned_account_id: 1 });
    });

    it("drops a selected account which is not available anymore", () => {
        const choice = resolveAccountChoice({ selection: 3 }, accounts, "carla");
        expect(choice).toMatchObject({ selection: null });
        expect(accountChoiceToPayload(choice)).toBeNull();
    });
});

describe("accountChoiceToPayload", () => {
    it("sends nothing if the user does not want an account", () => {
        expect(accountChoiceToPayload(resolveAccountChoice({ selection: "none" }, accounts, "ben"))).toEqual({});
    });

    it("requires a name for new accounts", () => {
        const choice = resolveAccountChoice({ selection: "new", newAccountName: "  " }, accounts, "ben");
        expect(accountChoiceToPayload(choice)).toBeNull();
    });
});

describe("name of a new account", () => {
    it("must differ from the selectable accounts, ignoring case and surrounding spaces", () => {
        const choice = resolveAccountChoice({ selection: "new", newAccountName: " anna " }, accounts, "carla");
        expect(choice.isNewAccountNameTaken).toBe(true);
        expect(accountChoiceToPayload(choice)).toBeNull();
    });

    it("does not matter if no account is created", () => {
        const choice = resolveAccountChoice({ selection: 2, newAccountName: "Anna" }, accounts, "carla");
        expect(accountChoiceToPayload(choice)).toEqual({ owned_account_id: 2 });
    });
});

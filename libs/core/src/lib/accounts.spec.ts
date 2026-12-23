import { Account, AccountBalanceMap, ClearingAccount, PersonalAccount, Transaction } from "@abrechnung/types";
import { computeAccountBalances, computeGroupSettlement, computeRedirectedBalanceEffect } from "./accounts";
import { computeTransactionBalanceEffect } from "./transactions";

const purchaseTemplate: Omit<Transaction, "id" | "debitor_shares" | "creditor_shares"> = {
    group_id: 0,
    type: "purchase" as const,
    billed_at: "2022-10-10",
    currency_conversion_rate: 1.0,
    currency_identifier: "EUR",
    name: "foobar",
    description: "",
    value: 0,
    split_mode: "shares",
    deleted: false,
    file_ids: [],
    files: {},
    position_ids: [],
    positions: {},
    tags: [],
    last_changed: new Date().toISOString(),
    is_wip: false,
};

const accountTemplate = {
    name: "foobar",
    group_id: 0,
    description: "",
    deleted: false,
    last_changed: new Date().toISOString(),
    is_wip: false,
};

const clearingAccountTemplate: Omit<ClearingAccount, "id" | "clearing_shares"> = {
    ...accountTemplate,
    type: "clearing" as const,
    date_info: "2022-01-01",
    tags: [],
};

const personalAccountTemplate: Omit<PersonalAccount, "id"> = {
    ...accountTemplate,
    type: "personal" as const,
};

describe("computeAccountBalances", () => {
    it("should compute the correct balance for one transaction", () => {
        const t: Transaction = {
            ...purchaseTemplate,
            id: 0,
            value: 100,
            creditor_shares: { 1: 1 },
            debitor_shares: { 1: 1, 2: 2, 3: 1 },
        };

        const accounts: PersonalAccount[] = [
            {
                ...personalAccountTemplate,
                id: 1,
            },
            {
                ...personalAccountTemplate,
                id: 2,
            },
            {
                ...personalAccountTemplate,
                id: 3,
            },
        ];

        const expectedBalances: AccountBalanceMap = {
            1: {
                balance: 75,
                beforeClearing: 75,
                totalConsumedPurchases: 25,
                totalPaidPurchases: 100,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            2: {
                balance: -50,
                beforeClearing: -50,
                totalConsumedPurchases: 50,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            3: {
                balance: -25,
                beforeClearing: -25,
                totalConsumedPurchases: 25,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
        };

        const balances = computeAccountBalances(accounts, [t]);
        expect(balances).toStrictEqual(expectedBalances);
    });

    it("should compute the correct balance for one transactions and a clearing account", () => {
        const t: Transaction = {
            ...purchaseTemplate,
            id: 0,
            value: 100,
            creditor_shares: { 1: 1 },
            debitor_shares: { 1: 1, 2: 1, 4: 2 },
        };

        const accounts: Account[] = [
            {
                ...personalAccountTemplate,
                id: 1,
            },
            {
                ...personalAccountTemplate,
                id: 2,
            },
            {
                ...personalAccountTemplate,
                id: 3,
            },
            {
                ...clearingAccountTemplate,
                id: 4,
                clearing_shares: { 3: 1 },
            },
        ];

        const expectedBalances: AccountBalanceMap = {
            1: {
                balance: 75,
                beforeClearing: 75,
                totalConsumedPurchases: 25,
                totalPaidPurchases: 100,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            2: {
                balance: -25,
                beforeClearing: -25,
                totalConsumedPurchases: 25,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            3: {
                balance: -50,
                beforeClearing: 0,
                totalConsumedPurchases: 50,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            4: {
                balance: 0,
                beforeClearing: -50,
                totalConsumedPurchases: 50,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {
                    3: -50,
                },
            },
        };

        const balances = computeAccountBalances(accounts, [t]);
        expect(balances).toStrictEqual(expectedBalances);
    });

    it("should compute the correct balance with multiple transactions and interdependent clearing accounts", () => {
        const transactions: Transaction[] = [
            {
                ...purchaseTemplate,
                id: 0,
                value: 100,
                creditor_shares: { 1: 1 },
                debitor_shares: { 1: 1, 2: 1, 4: 2 },
            },
            {
                ...purchaseTemplate,
                id: 1,
                value: 100,
                creditor_shares: { 3: 1 },
                debitor_shares: { 6: 1 },
            },
            {
                ...purchaseTemplate,
                id: 2,
                value: 100,
                creditor_shares: { 2: 1 },
                debitor_shares: { 5: 1, 7: 1 },
            },
        ];

        const accounts: Account[] = [
            {
                ...personalAccountTemplate,
                id: 1,
            },
            {
                ...personalAccountTemplate,
                id: 2,
            },
            {
                ...personalAccountTemplate,
                id: 3,
            },
            {
                ...clearingAccountTemplate,
                id: 4,
                date_info: "2022-10-10",
                clearing_shares: { 3: 1 },
            },
            {
                ...clearingAccountTemplate,
                id: 5,
                date_info: "2022-10-10",
                clearing_shares: { 4: 2, 1: 1, 2: 1 },
            },
            {
                ...clearingAccountTemplate,
                id: 6,
                date_info: "2022-10-10",
                clearing_shares: { 5: 1 },
            },
            {
                ...clearingAccountTemplate,
                id: 7,
                date_info: "2022-10-10",
                clearing_shares: {},
            },
        ];

        const expectedBalances: AccountBalanceMap = {
            1: {
                balance: 37.5,
                beforeClearing: 75,
                totalConsumedPurchases: 62.5,
                totalPaidPurchases: 100,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            2: {
                balance: 37.5,
                beforeClearing: 75,
                totalConsumedPurchases: 62.5,
                totalPaidPurchases: 100,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            3: {
                balance: -25,
                beforeClearing: 100,
                totalConsumedPurchases: 125,
                totalPaidPurchases: 100,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            4: {
                balance: 0,
                beforeClearing: -50,
                totalConsumedPurchases: 125,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: { 3: -125 },
            },
            5: {
                balance: 0,
                beforeClearing: -50,
                totalConsumedPurchases: 150,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: { 1: -37.5, 2: -37.5, 4: -75 },
            },
            6: {
                balance: 0,
                beforeClearing: -100,
                totalConsumedPurchases: 100,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: { 5: -100 },
            },
            7: {
                balance: -50,
                beforeClearing: -50,
                totalConsumedPurchases: 50,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
        };

        const balances = computeAccountBalances(accounts, transactions);
        expect(balances).toStrictEqual(expectedBalances);
    });

    it("should also work correctly for randomly sorted interdependent clearing accounts", () => {
        const transactions: Transaction[] = [
            {
                ...purchaseTemplate,
                id: 0,
                value: 100,
                creditor_shares: { 1: 1 },
                debitor_shares: { 3: 1 },
            },
        ];
        const accounts: Account[] = [
            {
                ...personalAccountTemplate,
                id: 1,
            },
            {
                ...personalAccountTemplate,
                id: 2,
            },
        ];
        const nClearingAccounts = 10;
        for (let i = 0; i < nClearingAccounts; i++) {
            accounts.push({
                ...clearingAccountTemplate,
                id: i + 3,
                clearing_shares: { [i + 4]: 1 },
            });
        }
        accounts.push({
            ...clearingAccountTemplate,
            id: nClearingAccounts + 1,
            clearing_shares: { 2: 1 },
        });
        const balances = computeAccountBalances(accounts, transactions);
        expect(balances).toHaveProperty("2");
        expect(balances[2]).toStrictEqual({
            balance: -100,
            beforeClearing: 0,
            totalConsumedPurchases: 100,
            totalPaidPurchases: 0,
            clearingResolution: {},
            totalReceivedTransfers: 0,
            totalPaidTransfers: 0,
        });
    });
});

describe("computeGroupSettlement", () => {
    it("should solve a simple 3 way inequality", () => {
        const balances: AccountBalanceMap = {
            1: {
                balance: 50,
                beforeClearing: 50,
                totalConsumedPurchases: 0,
                totalPaidPurchases: 50,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            2: {
                balance: -25,
                beforeClearing: -25,
                totalConsumedPurchases: 25,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            3: {
                balance: -25,
                beforeClearing: -25,
                totalConsumedPurchases: 25,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
        };

        const settlement = computeGroupSettlement(balances);
        expect(settlement.length).toBe(2);
        expect(settlement).toContainEqual({ creditorId: 2, debitorId: 1, paymentAmount: 25 });
        expect(settlement).toContainEqual({ creditorId: 3, debitorId: 1, paymentAmount: 25 });
    });
    it("should solve a more complex group balance with matching one to one payments", () => {
        const balances: AccountBalanceMap = {
            1: {
                balance: 100,
                beforeClearing: 100,
                totalConsumedPurchases: 0,
                totalPaidPurchases: 100,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            2: {
                balance: -50,
                beforeClearing: -50,
                totalConsumedPurchases: 50,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            3: {
                balance: -30,
                beforeClearing: -30,
                totalConsumedPurchases: 30,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            4: {
                balance: -80,
                beforeClearing: -80,
                totalConsumedPurchases: 80,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            5: {
                balance: 50,
                beforeClearing: 50,
                totalConsumedPurchases: 0,
                totalPaidPurchases: 50,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            6: {
                balance: -45,
                beforeClearing: -45,
                totalConsumedPurchases: 45,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            7: {
                balance: 65,
                beforeClearing: 65,
                totalConsumedPurchases: 0,
                totalPaidPurchases: 65,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            8: {
                balance: -10,
                beforeClearing: -10,
                totalConsumedPurchases: 10,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            9: {
                balance: -60,
                beforeClearing: -60,
                totalConsumedPurchases: 60,
                totalPaidPurchases: 0,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
            10: {
                balance: 60,
                beforeClearing: 60,
                totalConsumedPurchases: 0,
                totalPaidPurchases: 60,
                totalReceivedTransfers: 0,
                totalPaidTransfers: 0,
                clearingResolution: {},
            },
        };

        const settlement = computeGroupSettlement(balances);
        expect(settlement.length).toBe(7);
        expect(settlement).toContainEqual({ creditorId: 9, debitorId: 10, paymentAmount: 60 });
        expect(settlement).toContainEqual({ creditorId: 2, debitorId: 5, paymentAmount: 50 });
        expect(settlement).toContainEqual({ creditorId: 4, debitorId: 1, paymentAmount: 80 });
        expect(settlement).toContainEqual({ creditorId: 6, debitorId: 7, paymentAmount: 45 });
        expect(settlement).toContainEqual({ creditorId: 3, debitorId: 7, paymentAmount: 20 });
        expect(settlement).toContainEqual({ creditorId: 3, debitorId: 1, paymentAmount: 10 });
        expect(settlement).toContainEqual({ creditorId: 8, debitorId: 1, paymentAmount: 10 });
    });
});

describe("computeRedirectedBalanceEffect", () => {
    const tx = (debitor_shares: Record<number, number>, creditor_shares: Record<number, number>): Transaction => ({
        ...purchaseTemplate,
        id: 1,
        value: 100,
        debitor_shares,
        creditor_shares,
    });
    const clearing = (id: number, clearing_shares: Record<number, number>): ClearingAccount => ({
        ...clearingAccountTemplate,
        id,
        clearing_shares,
    });
    const personal = (id: number): PersonalAccount => ({ ...personalAccountTemplate, id });

    it("includes amounts that only reach the account through a clearing account", () => {
        const accounts: Account[] = [personal(1), personal(2), clearing(10, { 1: 1, 2: 3 })];
        const t = tx({ 10: 1 }, { 2: 1 });
        const effect = computeTransactionBalanceEffect(t);
        const result = computeRedirectedBalanceEffect(effect, [accounts[2] as ClearingAccount], 1);
        expect(result).toBeCloseTo(-25);
        expect(result).toBeCloseTo(computeAccountBalances(accounts, [t])[1].balance);
    });

    it("adds explicit share and redirected share", () => {
        const accounts: Account[] = [personal(1), personal(2), clearing(10, { 1: 1, 2: 1 })];
        const t = tx({ 1: 1, 10: 1 }, { 2: 1 });
        const effect = computeTransactionBalanceEffect(t);
        expect(computeRedirectedBalanceEffect(effect, [accounts[2] as ClearingAccount], 1)).toBeCloseTo(-75);
    });

    it("follows nested clearing accounts", () => {
        const accounts: Account[] = [personal(1), personal(2), clearing(10, { 11: 1 }), clearing(11, { 1: 1, 2: 1 })];
        const t = tx({ 10: 1 }, { 2: 1 });
        const effect = computeTransactionBalanceEffect(t);
        const clearings = [accounts[2], accounts[3]] as ClearingAccount[];
        expect(computeRedirectedBalanceEffect(effect, clearings, 1)).toBeCloseTo(-50);
    });

    it("returns undefined when the transaction does not reach the account", () => {
        const t = tx({ 3: 1 }, { 3: 1 });
        const effect = computeTransactionBalanceEffect(t);
        expect(computeRedirectedBalanceEffect(effect, [clearing(10, { 2: 1 })], 1)).toBeUndefined();
    });

    it("terminates on clearing cycles", () => {
        const t = tx({ 10: 1 }, { 2: 1 });
        const effect = computeTransactionBalanceEffect(t);
        const clearings = [clearing(10, { 11: 1 }), clearing(11, { 10: 1 })];
        expect(computeRedirectedBalanceEffect(effect, clearings, 1)).toBeUndefined();
    });
});

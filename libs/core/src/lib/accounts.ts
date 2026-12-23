import {
    Account,
    AccountBalanceMap,
    ClearingAccount,
    ClearingShares,
    Transaction,
    TransactionBalanceEffect,
} from "@abrechnung/types";
import { fromISOString } from "@abrechnung/utils";
import { computeTransactionBalanceEffect } from "./transactions";

export type AccountSortMode = "last_changed" | "name" | "description" | "dateInfo";

const lastChangeComparer = (a1: Account, a2: Account) => {
    return fromISOString(a2.last_changed).getTime() - fromISOString(a1.last_changed).getTime();
};

export const getAccountSortFunc = (
    sortMode: AccountSortMode,
    wipAtTop = false
): ((a1: Account, a2: Account) => number) => {
    const sortingLookup = {
        personal: 50,
        clearing: 100,
    };
    const baseComparer = (a1: Account, a2: Account) => {
        if (wipAtTop) {
            return sortingLookup[a1.type] - sortingLookup[a2.type] || +a2.is_wip - +a1.is_wip;
        }
        return sortingLookup[a1.type] - sortingLookup[a2.type];
    };
    switch (sortMode) {
        case "last_changed":
            return (a1, a2) => baseComparer(a1, a2) || lastChangeComparer(a1, a2);
        case "name":
            return (a1, a2) => baseComparer(a1, a2) || a1.name.toLowerCase().localeCompare(a2.name.toLowerCase());
        case "description":
            return (a1, a2) =>
                baseComparer(a1, a2) || a1.description.toLowerCase().localeCompare(a2.description.toLowerCase());
        case "dateInfo":
            return (a1, a2) =>
                baseComparer(a1, a2) ||
                (a1.type === "clearing" &&
                a2.type === "clearing" &&
                a1.date_info !== "" &&
                a1.date_info != null &&
                a2.date_info !== "" &&
                a2.date_info != null
                    ? fromISOString(a1.date_info).getTime() - fromISOString(a2.date_info).getTime()
                    : lastChangeComparer(a1, a2));
    }
};

export const computeAccountBalances = (accounts: Account[], transactions: Transaction[]): AccountBalanceMap => {
    const accountBalances: AccountBalanceMap = accounts.reduce<AccountBalanceMap>((balances, account) => {
        balances[account.id] = {
            balance: 0,
            beforeClearing: 0,
            totalConsumedPurchases: 0,
            totalPaidPurchases: 0,
            totalReceivedTransfers: 0,
            totalPaidTransfers: 0,
            clearingResolution: {},
        };
        return balances;
    }, {});

    const balanceEffects: Array<TransactionBalanceEffect & { transaction: Transaction }> = transactions.map((t) => ({
        ...computeTransactionBalanceEffect(t),
        transaction: t,
    }));

    for (const balanceEffect of balanceEffects) {
        for (const accountIdStr in balanceEffect) {
            const accountId = Number(accountIdStr);
            const balance = accountBalances[accountId];
            if (balance) {
                balance.balance += balanceEffect[accountId].total;
                balance.beforeClearing = balance.balance;
                if (balanceEffect.transaction.type === "transfer") {
                    balance.totalReceivedTransfers +=
                        balanceEffect[accountId].commonDebitors + balanceEffect[accountId].positions;
                    balance.totalPaidTransfers += balanceEffect[accountId].commonCreditors;
                } else {
                    // mimo or purchase
                    balance.totalConsumedPurchases +=
                        balanceEffect[accountId].commonDebitors + balanceEffect[accountId].positions;
                    balance.totalPaidPurchases += balanceEffect[accountId].commonCreditors;
                }
            }
        }
    }

    // linearize the account dependency graph to properly redistribute clearing accounts
    const shareMap: Map<number, ClearingShares> = accounts.reduce((map, acc) => {
        if (acc.type === "clearing" && acc.clearing_shares != null && Object.keys(acc.clearing_shares).length) {
            map.set(acc.id, acc.clearing_shares);
        }
        return map;
    }, new Map<number, ClearingShares>());
    const clearingDependencies: Map<number, Set<number>> = new Map();
    const inDegree: Map<number, number> = new Map(accounts.map((a: Account) => [a.id, 0]));

    shareMap.forEach((shares: ClearingShares, accountID: number) => {
        // TODO: maybe functionalize
        for (const nextAccountIDStr of Object.keys(shares)) {
            const nextAccountID = Number(nextAccountIDStr);

            const degree = inDegree.get(nextAccountID);
            if (degree !== undefined) {
                inDegree.set(nextAccountID, degree + 1);
            }
            const dependencies = clearingDependencies.get(nextAccountID);
            if (dependencies) {
                dependencies.add(accountID);
            } else {
                clearingDependencies.set(nextAccountID, new Set<number>([accountID]));
            }
        }
    });
    const zeroDegreeAccounts: number[] = [...shareMap.keys()].filter(
        (accountID) => inDegree.get(accountID) === 0 || inDegree.get(accountID) === undefined // TODO: check whether undefined check makes sense here
    );
    const sorting = [];

    while (zeroDegreeAccounts.length > 0) {
        const node = zeroDegreeAccounts.pop();
        if (node === undefined) {
            throw new Error("error computing transaction balances");
        }
        const shares = shareMap.get(node);
        if (shares !== undefined) {
            sorting.push(node);
            for (const nextAccountIDStr of Object.keys(shares)) {
                const nextAccountID = Number(nextAccountIDStr);
                const degree = inDegree.get(nextAccountID);
                if (degree) {
                    const newDegree = degree - 1;
                    inDegree.set(nextAccountID, newDegree);
                    if (newDegree <= 0) {
                        zeroDegreeAccounts.push(nextAccountID);
                    }
                }
            }
        }
    }

    for (const clearing of sorting) {
        const clearingShares = shareMap.get(clearing);
        if (clearingShares === undefined || Object.keys(clearingShares).length === 0) {
            continue;
        }

        const balance = accountBalances[clearing];
        if (balance === undefined) {
            continue;
        }

        const toSplit = balance.balance;
        balance.balance = 0;
        const totalShares = Object.values(clearingShares).reduce((acc: number, curr: number) => curr + acc, 0);
        for (const [accIDStr, shares] of Object.entries(clearingShares)) {
            const accID = Number(accIDStr);
            const accShare = (toSplit * shares) / totalShares;
            const clearingBalance = accountBalances[clearing];
            if (clearingBalance === undefined) {
                console.error("unexpected error");
                continue;
            }
            const clearingResolutionAcc = clearingBalance.clearingResolution[accID];
            if (clearingResolutionAcc) {
                clearingBalance.clearingResolution[accID] = clearingResolutionAcc + accShare;
            } else {
                clearingBalance.clearingResolution[accID] = accShare;
            }

            const accBalance = accountBalances[accID];
            if (accBalance) {
                accBalance.balance += accShare;
                if (accShare > 0) {
                    // TODO: this is not fully accurate since we assume here that no transfer was booked onto a clearing account
                    accBalance.totalPaidPurchases += Math.abs(accShare);
                } else {
                    // TODO: this is not fully accurate since we assume here that no transfer was booked onto a clearing account
                    accBalance.totalConsumedPurchases += Math.abs(accShare);
                }
            }
        }
    }

    return accountBalances;
};

export interface BalanceChangeOrigin {
    type: "clearing" | "transaction";
    id: number;
}

export interface BalanceHistoryEntry {
    date: string;
    change: number;
    balance: number;
    changeOrigin: BalanceChangeOrigin;
}

export const computeAccountBalanceHistory = (
    accountId: number,
    clearingAccounts: ClearingAccount[],
    balances: AccountBalanceMap,
    transactions: Transaction[], // sorted after last change date
    transactionBalanceEffects: { [k: number]: TransactionBalanceEffect }
): BalanceHistoryEntry[] => {
    if (transactions.length === 0) {
        return [];
    }

    const balanceChanges: Omit<BalanceHistoryEntry, "balance">[] = [];
    for (const transaction of transactions) {
        const balanceEffect = transactionBalanceEffects[transaction.id];
        const a = balanceEffect[accountId];
        if (a) {
            balanceChanges.push({
                date: transaction.billed_at,
                change: a.total,
                changeOrigin: {
                    type: "transaction",
                    id: transaction.id,
                },
            });
        }
    }

    for (const account of clearingAccounts) {
        if (balances[account.id]?.clearingResolution[accountId] !== undefined) {
            balanceChanges.push({
                date: account.date_info,
                change: balances[account.id].clearingResolution[accountId],
                changeOrigin: {
                    type: "clearing",
                    id: account.id,
                },
            });
        }
    }
    balanceChanges.sort((a1, a2) => a1.date.localeCompare(a2.date));

    const accumulatedBalanceChanges: BalanceHistoryEntry[] = [];
    let currBalance = 0;
    for (const change of balanceChanges) {
        currBalance += change.change;
        accumulatedBalanceChanges.push({
            ...change,
            balance: currBalance,
        });
    }

    return accumulatedBalanceChanges;
};

export type SettlementPlanItem = { creditorId: number; debitorId: number; paymentAmount: number };
export type SettlementPlan = Array<SettlementPlanItem>;
type SimplifiedBalances = Array<[number, number]>; // map of account ids to balances

const balanceSortCompareFn = (a: [number, number], b: [number, number]) => {
    return Math.abs(a[1]) - Math.abs(b[1]);
};

// assumes a sorted balance list
const extractOneToOneSettlements = (
    creditors: SimplifiedBalances,
    debitors: SimplifiedBalances,
    result: SettlementPlan
): void => {
    // all input parameters are also output parameters
    let credI = 0;
    let debI = 0;
    while (credI < creditors.length && debI < debitors.length) {
        const [creditor, creditorBalance] = creditors[credI];
        const [debitor, debitorBalance] = debitors[debI];
        if (Math.abs(creditorBalance) === Math.abs(debitorBalance)) {
            creditors.splice(credI, 1);
            debitors.splice(debI, 1);
            result.push({ creditorId: debitor, debitorId: creditor, paymentAmount: creditorBalance });
            continue;
        } else if (debI == debitors.length - 1) {
            credI++;
        } else if (credI == creditors.length - 1) {
            debI++;
        } else if (Math.abs(creditorBalance) < Math.abs(debitorBalance)) {
            credI++;
        } else {
            debI++;
        }
    }
};

export const computeGroupSettlement = (balances: AccountBalanceMap): SettlementPlan => {
    const b: SimplifiedBalances = Object.entries(balances).map(([accountId, balance]) => {
        return [Number(accountId), balance.balance];
    }, {});
    const creditors = b.filter(([, balance]) => balance > 0);
    const debitors = b.filter(([, balance]) => balance < 0);

    const result: SettlementPlan = [];
    while (creditors.length > 0 && debitors.length > 0) {
        creditors.sort(balanceSortCompareFn);
        debitors.sort(balanceSortCompareFn);
        extractOneToOneSettlements(creditors, debitors, result);
        const nextDebitor = debitors.pop();
        const nextCreditor = creditors.pop();
        if (nextDebitor == undefined || nextCreditor == undefined) {
            break;
        }
        const [debitor, debitorBalance] = nextDebitor;
        const [creditor, creditorBalance] = nextCreditor;

        let amount;
        if (Math.abs(debitorBalance) > Math.abs(creditorBalance)) {
            amount = Math.abs(creditorBalance);
        } else {
            amount = Math.abs(debitorBalance);
        }
        result.push({ creditorId: debitor, debitorId: creditor, paymentAmount: amount });
        const newDebitorBalance = debitorBalance + amount;
        if (newDebitorBalance < 0) {
            debitors.push([debitor, newDebitorBalance]);
        }

        const newCreditorBalance = creditorBalance - amount;
        if (newCreditorBalance > 0) {
            creditors.push([creditor, newCreditorBalance]);
        }
    }

    return result.filter((planItem) => Math.round((planItem.paymentAmount + Number.EPSILON) * 100) / 100 !== 0);
};

// Fraction of an amount booked on each account that ends up on accountId once clearing accounts are resolved.
// Only accounts that reach accountId at all are contained in the result (accountId itself maps to 1).
// This does not depend on any transaction, so compute it once per account / clearing account change
// and reuse it for every transaction via computeRedirectedBalanceEffect.
export const computeClearingFractions = (
    clearingAccounts: ClearingAccount[],
    accountId: number
): Map<number, number> => {
    const sharesByClearingId = new Map<number, ClearingShares>();
    for (const clearing of clearingAccounts) {
        if (clearing.clearing_shares != null && Object.keys(clearing.clearing_shares).length > 0) {
            sharesByClearingId.set(clearing.id, clearing.clearing_shares);
        }
    }
    // fraction of an amount booked on `from` that ends up on accountId
    const fractionReaching = (from: number, visiting: Set<number>): number => {
        if (from === accountId) {
            return 1;
        }
        const shares = sharesByClearingId.get(from);
        // The backend rejects clearing cycles, but unsaved (wip) accounts in the frontend state may still contain
        // one, so make sure we terminate.
        if (shares === undefined || visiting.has(from)) {
            return 0;
        }
        const totalShares = Object.values(shares).reduce((acc, curr) => acc + curr, 0);
        if (totalShares === 0) {
            return 0;
        }
        visiting.add(from);
        let fraction = 0;
        for (const [nextIdStr, share] of Object.entries(shares)) {
            fraction += (share / totalShares) * fractionReaching(Number(nextIdStr), visiting);
        }
        visiting.delete(from);
        return fraction;
    };

    const fractions = new Map<number, number>([[accountId, 1]]);
    for (const clearingId of sharesByClearingId.keys()) {
        const fraction = fractionReaching(clearingId, new Set<number>());
        if (fraction !== 0) {
            fractions.set(clearingId, fraction);
        }
    }
    return fractions;
};

// Balance effect of one transaction on an account, including amounts that reach it only through clearing accounts.
// `fractions` must come from computeClearingFractions for the account in question.
// Returns undefined if the transaction does not reach the account at all.
export const computeRedirectedBalanceEffect = (
    balanceEffect: TransactionBalanceEffect,
    fractions: Map<number, number>
): number | undefined => {
    let total: number | undefined = undefined;
    for (const idStr of Object.keys(balanceEffect)) {
        const id = Number(idStr);
        const fraction = fractions.get(id);
        if (fraction !== undefined) {
            total = (total ?? 0) + balanceEffect[id].total * fraction;
        }
    }
    return total;
};

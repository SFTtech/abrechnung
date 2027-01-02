import { expect, test, type APIRequestContext } from "@playwright/test";
import { apiLogin, E2E_JOINER, expectLoggedIn, login } from "./helpers";

type Headers = Record<string, string>;

async function post<T>(request: APIRequestContext, headers: Headers, url: string, data: object): Promise<T> {
    const resp = await request.post(url, { headers, data });
    expect(resp.ok()).toBeTruthy();
    return (await resp.json()) as T;
}

/** creates a group with the given personal accounts and an invite as the default e2e user */
async function createGroup(request: APIRequestContext, name: string, accountNames: string[]) {
    const headers = await apiLogin(request, "e2e-join-session");
    const group = await post<{ id: number }>(request, headers, "/api/v1/groups", { name, currency_identifier: "EUR" });
    const accounts: { id: number }[] = [];
    for (const accountName of accountNames) {
        // oxlint-disable-next-line no-await-in-loop
        const account = await post<{ id: number }>(request, headers, `/api/v1/groups/${group.id}/accounts`, {
            type: "personal",
            name: accountName,
            description: "",
        });
        accounts.push(account);
    }
    const invite = await post<{ token: string }>(request, headers, `/api/v1/groups/${group.id}/invites`, {
        description: "",
        single_use: false,
        join_as_editor: false,
        valid_until: null,
    });

    const fetchJoinerMembership = async () => {
        const resp = await request.get(`/api/v1/groups/${group.id}/members`, { headers });
        const members = (await resp.json()) as { username: string; owned_account_id: number | null }[];
        return members.find((member) => member.username === E2E_JOINER.username);
    };
    return { headers, group, accounts, token: invite.token, fetchJoinerMembership };
}

test.describe("joining a group", () => {
    test.beforeEach(async ({ page }) => {
        await login(page, E2E_JOINER);
        await expectLoggedIn(page);
    });

    test("the account named like the user is preselected", async ({ page, request }) => {
        const { accounts, token, fetchJoinerMembership } = await createGroup(request, "join matching", [
            "Anna",
            "E2E-Joiner",
        ]);
        await page.goto(`/invite/${token}`);
        await expect(page.getByRole("radio", { name: "E2E-Joiner" })).toBeChecked();
        await page.getByRole("button", { name: "Join" }).click();
        await expect(page).not.toHaveURL(/\/invite\//);
        expect((await fetchJoinerMembership())?.owned_account_id).toBe(accounts[1].id);
    });

    test("an explicit choice is required, taken accounts are reported", async ({ page, request }) => {
        const { headers, group, accounts, token, fetchJoinerMembership } = await createGroup(request, "join taken", [
            "Anna",
            "Ben",
        ]);
        await page.goto(`/invite/${token}`);
        const join = page.getByRole("button", { name: "Join" });
        await expect(join).toBeDisabled();

        await page.getByRole("radio", { name: "Anna" }).check();
        await expect(join).toBeEnabled();

        // someone else takes the account before the user joins
        const profile = (await (await request.get("/api/v1/profile", { headers })).json()) as { id: number };
        const resp = await request.post(`/api/v1/groups/${group.id}/members/${profile.id}/owned-account`, {
            headers,
            data: { owned_account_id: accounts[0].id },
        });
        expect(resp.ok()).toBeTruthy();

        await join.click();
        await expect(page.getByRole("alert")).toContainText("not available anymore");
        await expect(join).toBeDisabled();
        expect(await fetchJoinerMembership()).toBeUndefined();

        await expect(page.getByRole("radio", { name: "Anna" })).toHaveCount(0);
        await page.getByRole("radio", { name: "Ben" }).check();
        await join.click();
        await expect(page).not.toHaveURL(/\/invite\//);
        expect((await fetchJoinerMembership())?.owned_account_id).toBe(accounts[1].id);
    });

    test("a new account is suggested if there is nothing to select", async ({ page, request }) => {
        const { token, fetchJoinerMembership } = await createGroup(request, "join new", []);
        await page.goto(`/invite/${token}`);
        await expect(page.getByLabel("Account name")).toHaveValue(E2E_JOINER.username);
        await page.getByRole("button", { name: "Join" }).click();
        await expect(page).not.toHaveURL(/\/invite\//);
        expect((await fetchJoinerMembership())?.owned_account_id).not.toBeNull();
    });

    test("a new account cannot take an existing name", async ({ page, request }) => {
        const { headers, group, accounts, token, fetchJoinerMembership } = await createGroup(request, "join name", [
            "Anna",
            "Ben",
        ]);
        // Ben belongs to someone else and is therefore not listed
        const profile = (await (await request.get("/api/v1/profile", { headers })).json()) as { id: number };
        const resp = await request.post(`/api/v1/groups/${group.id}/members/${profile.id}/owned-account`, {
            headers,
            data: { owned_account_id: accounts[1].id },
        });
        expect(resp.ok()).toBeTruthy();

        await page.goto(`/invite/${token}`);
        const join = page.getByRole("button", { name: "Join" });
        await page.getByRole("radio", { name: /create a new account/i }).check();
        const name = page.getByLabel("Account name");

        await name.fill("anna");
        await expect(page.getByText("An account with this name already exists")).toBeVisible();
        await expect(join).toBeDisabled();

        await name.fill("ben");
        await join.click();
        await expect(page.getByRole("alert")).toContainText('An account named "ben" already exists');
        expect(await fetchJoinerMembership()).toBeUndefined();

        await name.fill("Carla");
        await join.click();
        await expect(page).not.toHaveURL(/\/invite\//);
        expect((await fetchJoinerMembership())?.owned_account_id).not.toBeNull();
    });

    test("the own account can be changed and released in the group settings", async ({ page, request }) => {
        const { headers, group, accounts, token, fetchJoinerMembership } = await createGroup(request, "join settings", [
            "Anna",
            "Ben",
        ]);
        const profile = (await (await request.get("/api/v1/profile", { headers })).json()) as { id: number };
        const resp = await request.post(`/api/v1/groups/${group.id}/members/${profile.id}/owned-account`, {
            headers,
            data: { owned_account_id: accounts[0].id },
        });
        expect(resp.ok()).toBeTruthy();

        await page.goto(`/invite/${token}`);
        await page.getByRole("radio", { name: "Ben" }).check();
        await page.getByRole("button", { name: "Join" }).click();
        await expect(page).not.toHaveURL(/\/invite\//);

        // navigate within the app: after a reload it renders from the cached group list, which may not contain the
        // new group yet, and redirects to the 404 page
        const navigation = page.getByRole("navigation");
        await navigation.locator(`a[href$="groups/${group.id}"]`).click();
        await navigation.getByRole("link", { name: "Settings", exact: true }).click();
        const select = page.getByRole("combobox", { name: /this account is you/i });
        await expect(select).toHaveText("Ben");
        await select.click();
        await expect(page.getByRole("option", { name: "Anna (owned by e2e-user)" })).toBeDisabled();
        await page.getByRole("option", { name: "None" }).click();

        await expect(select).toHaveText("None");
        await expect.poll(async () => (await fetchJoinerMembership())?.owned_account_id).toBeNull();
    });

    test("joining without an account", async ({ page, request }) => {
        const { token, fetchJoinerMembership } = await createGroup(request, "join none", ["Anna"]);
        await page.goto(`/invite/${token}`);
        await page.getByRole("radio", { name: /don't need an account/i }).check();
        await page.getByRole("button", { name: "Join" }).click();
        await expect(page).not.toHaveURL(/\/invite\//);
        expect(await fetchJoinerMembership()).toMatchObject({ owned_account_id: null });
    });
});

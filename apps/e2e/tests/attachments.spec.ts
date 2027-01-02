import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { apiLogin, expectLoggedIn, login } from "./helpers";

const PDF_CONTENT = Buffer.from("%PDF-1.4\n%%EOF\n");

/** creates a group with a single account and returns the url of a new purchase in it */
async function createGroup(request: APIRequestContext, name: string) {
    const headers = await apiLogin(request, "e2e-attachment-session");
    const groupResp = await request.post("/api/v1/groups", { headers, data: { name, currency_identifier: "EUR" } });
    const group = (await groupResp.json()) as { id: number };
    const accountResp = await request.post(`/api/v1/groups/${group.id}/accounts`, {
        headers,
        data: { type: "personal", name: "Anna", description: "" },
    });
    const account = (await accountResp.json()) as { id: number };
    const transactionResp = await request.post(`/api/v1/groups/${group.id}/transactions`, {
        headers,
        data: {
            type: "purchase",
            name: "Invoice test",
            description: "",
            value: 10,
            currency_identifier: "EUR",
            currency_conversion_rate: 1,
            billed_at: "2027-01-01",
            creditor_shares: { [account.id]: 1 },
            debitor_shares: { [account.id]: 1 },
            split_mode: "shares",
        },
    });
    expect(transactionResp.ok()).toBeTruthy();
    const transaction = (await transactionResp.json()) as { id: number };
    return `/groups/${group.id}/transactions/${transaction.id}`;
}

/** the data is created before logging in, as the web app shows a 404 page for groups missing from its cached list */
async function openNewPurchase(page: Page, request: APIRequestContext, groupName: string) {
    const url = await createGroup(request, groupName);
    await login(page);
    await expectLoggedIn(page);
    await page.goto(url);
}

// the edit button is an icon without an accessible name
const editButton = (page: Page) => page.getByRole("main").locator("button.MuiIconButton-colorPrimary").first();

async function save(page: Page) {
    const saveButton = page.getByRole("button", { name: "Save" });
    await saveButton.click();
    await expect(saveButton).toHaveCount(0);
}

async function chooseFile(page: Page, file: { name: string; mimeType: string; buffer: Buffer }) {
    const chooser = page.waitForEvent("filechooser");
    await page.getByRole("dialog").getByRole("button", { name: "Choose File" }).click();
    await (await chooser).setFiles(file);
}

test.describe("transaction attachments", () => {
    test("a pdf can be attached, opened, downloaded and deleted", async ({ page, request }) => {
        await openNewPurchase(page, request, "pdf attachment");
        await editButton(page).click();
        await page.getByRole("button", { name: "Add Attachment" }).click();
        await chooseFile(page, { name: "Invoice 27.12.2026.pdf", mimeType: "application/pdf", buffer: PDF_CONTENT });

        const uploadDialog = page.getByRole("dialog");
        await expect(uploadDialog.getByLabel("File Name")).toHaveValue("Invoice 27-12-2026");
        await uploadDialog.getByRole("button", { name: "Add", exact: true }).click();

        // the not yet saved attachment can already be opened
        const tile = page.getByRole("button", { name: "Invoice 27-12-2026" });
        await tile.click();
        await expect(page.getByRole("dialog").getByRole("link", { name: "Open" })).toHaveAttribute("href", /^blob:/);
        await page.keyboard.press("Escape");

        await save(page);

        await page.reload();
        await tile.click();
        const viewDialog = page.getByRole("dialog");
        await expect(viewDialog.getByRole("button", { name: "Delete" })).toHaveCount(0);

        const download = page.waitForEvent("download");
        await viewDialog.getByRole("link", { name: "Download" }).click();
        const downloaded = await download;
        expect(downloaded.suggestedFilename()).toBe("Invoice 27-12-2026.pdf");
        const chunks: Buffer[] = [];
        for await (const chunk of await downloaded.createReadStream()) {
            chunks.push(chunk as Buffer);
        }
        expect(Buffer.concat(chunks)).toEqual(PDF_CONTENT);

        const newTab = page.context().waitForEvent("page");
        await viewDialog.getByRole("link", { name: "Open" }).click();
        await (await newTab).close();
        await page.keyboard.press("Escape");

        await editButton(page).click();
        await tile.click();
        await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
        await save(page);
        await expect(tile).toHaveCount(0);
    });

    test("a pdf above the server limit is rejected when picked", async ({ page, request }) => {
        await openNewPurchase(page, request, "large attachment");
        await editButton(page).click();
        await page.getByRole("button", { name: "Add Attachment" }).click();
        const buffer = Buffer.concat([PDF_CONTENT, Buffer.alloc(1024 * 1024)]);
        await chooseFile(page, { name: "large.pdf", mimeType: "application/pdf", buffer });

        const dialog = page.getByRole("dialog");
        await expect(dialog.getByRole("alert")).toContainText("the maximum is 1024 KB");
        await expect(dialog.getByRole("button", { name: "Add", exact: true })).toBeDisabled();
    });

    test("an image can be attached and downloaded", async ({ page, request }) => {
        await openNewPurchase(page, request, "image attachment");
        await editButton(page).click();
        await page.getByRole("button", { name: "Add Attachment" }).click();
        const buffer = await page.screenshot();
        await chooseFile(page, { name: "receipt.png", mimeType: "image/png", buffer });
        await page.getByRole("dialog").getByRole("button", { name: "Add", exact: true }).click();
        await save(page);
        await page.reload();
        const image = page.getByRole("img", { name: "receipt" });
        await expect(image).toHaveAttribute("src", /^blob:/);

        await image.click();
        const download = page.waitForEvent("download");
        await page.getByRole("dialog").getByRole("link", { name: "Download" }).click();
        expect((await download).suggestedFilename()).toBe("receipt.png");
    });
});

import { attachmentNameFromFileName } from "./attachments";

describe("attachmentNameFromFileName", () => {
    it("strips the extension", () => {
        expect(attachmentNameFromFileName("invoice.pdf")).toEqual("invoice");
    });

    it("replaces the remaining dots", () => {
        expect(attachmentNameFromFileName("Invoice 27.12.2026.pdf")).toEqual("Invoice 27-12-2026");
    });

    it("keeps names without an extension", () => {
        expect(attachmentNameFromFileName("invoice")).toEqual("invoice");
    });

    it("never returns an empty name", () => {
        expect(attachmentNameFromFileName(".pdf")).toEqual("-pdf");
    });
});

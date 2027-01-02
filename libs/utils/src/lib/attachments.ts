export const PDF_MIME_TYPE = "application/pdf";

// the backend does not allow dots in attachment names
export const sanitizeAttachmentName = (name: string): string => name.replaceAll(".", "-");

export const attachmentNameFromFileName = (fileName: string): string => {
    const extensionStart = fileName.lastIndexOf(".");
    const stem = extensionStart > 0 ? fileName.slice(0, extensionStart) : fileName;
    return sanitizeAttachmentName(stem);
};

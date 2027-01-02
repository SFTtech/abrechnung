export const PDF_MIME_TYPE = "application/pdf";

const FILE_EXTENSIONS: Record<string, string> = {
    [PDF_MIME_TYPE]: "pdf",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/bmp": "bmp",
    "image/webp": "webp",
};

// the backend does not allow dots in attachment names
export const sanitizeAttachmentName = (name: string): string => name.replaceAll(".", "-");

export const attachmentNameFromFileName = (fileName: string): string => {
    const extensionStart = fileName.lastIndexOf(".");
    const stem = extensionStart > 0 ? fileName.slice(0, extensionStart) : fileName;
    return sanitizeAttachmentName(stem);
};

// attachment names are stored without an extension
export const attachmentDownloadName = (name: string, mimeType: string | null): string => {
    const extension = mimeType ? FILE_EXTENSIONS[mimeType] : undefined;
    return extension ? `${name}.${extension}` : name;
};

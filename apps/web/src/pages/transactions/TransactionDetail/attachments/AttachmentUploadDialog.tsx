import { NewFile } from "@abrechnung/api";
import { wipFileAdded } from "@abrechnung/redux";
import { PDF_MIME_TYPE, attachmentNameFromFileName, sanitizeAttachmentName, toBase64 } from "@abrechnung/utils";
import {
    Alert,
    Box,
    Button,
    Dialog,
    DialogActions,
    DialogContent,
    DialogTitle,
    LinearProgress,
    TextField,
    Typography,
} from "@mui/material";
import { PictureAsPdf } from "@mui/icons-material";
import imageCompression from "browser-image-compression";
import React, { useState } from "react";
import { useAppDispatch } from "@/store";
import { useConfig } from "@/core/config";
import placeholderImg from "./PlaceholderImage.svg";
import { useTranslation } from "react-i18next";

interface Props {
    groupId: number;
    transactionId: number;
    show: boolean;
    onClose: () => void;
}

const MAX_IMAGE_SIZE_MB = 1;

// keep the aspect ratio of the selected image, but never grow beyond the dialog / viewport
const previewImageStyle: React.CSSProperties = {
    maxWidth: "100%",
    maxHeight: "60vh",
    width: "auto",
    height: "auto",
    objectFit: "contain",
};

export const AttachmentUploadDialog: React.FC<Props> = ({ groupId, transactionId, show, onClose }) => {
    const { t } = useTranslation();
    const dispatch = useAppDispatch();
    // configured on the server in KiB
    const { max_uploadable_file_size: maxFileSizeKiB } = useConfig();
    const [selectedFile, setSelectedFile] = useState<NewFile | undefined>(undefined);
    const [compressionProgress, setCompressionProgress] = useState<number | undefined>(undefined);
    const [error, setError] = useState<string | undefined>(undefined);

    const compressImage = async (file: File): Promise<File | undefined> => {
        setCompressionProgress(0);
        const options = {
            maxSizeMB: Math.min(MAX_IMAGE_SIZE_MB, maxFileSizeKiB / 1024),
            useWebWorker: true,
            onProgress: setCompressionProgress,
        };

        try {
            const compressedImage = await imageCompression(file, options);
            setCompressionProgress(undefined);
            return compressedImage;
        } catch (e) {
            setCompressionProgress(undefined);
            setError(`Failed to compress image! ${(e as any).message}`);
            return undefined;
        }
    };

    const selectFile: React.ChangeEventHandler<HTMLInputElement> = async (event) => {
        const file = event.target.files?.[0];
        // allow selecting the same file again, e.g. after an error
        event.target.value = "";
        if (!file) {
            return;
        }
        setError(undefined);
        setSelectedFile(undefined);
        const renamedFile = new File([file], attachmentNameFromFileName(file.name), { type: file.type });
        // only images can be shrunk in the browser
        const preparedFile = file.type === PDF_MIME_TYPE ? renamedFile : await compressImage(renamedFile);
        if (!preparedFile) {
            return;
        }
        if (preparedFile.size > maxFileSizeKiB * 1024) {
            setError(t("attachments.fileTooLarge", { maxSize: maxFileSizeKiB }));
            return;
        }
        try {
            const content = await toBase64(preparedFile);
            setSelectedFile({
                content,
                filename: preparedFile.name,
                mime_type: preparedFile.type,
            });
        } catch (e) {
            setError(`Error during file upload: ${(e as any).message}`);
        }
    };

    const onFilenameChange: React.ChangeEventHandler<HTMLInputElement> = (event) => {
        if (event.target.value == null) {
            return;
        }
        setSelectedFile((prev) => {
            if (!prev) {
                return prev;
            }

            return { ...prev, filename: sanitizeAttachmentName(event.target.value) };
        });
    };

    const upload = () => {
        if (!selectedFile) {
            return;
        }
        dispatch(wipFileAdded({ groupId, transactionId, file: selectedFile }));
        onClose();
        setError(undefined);
        setSelectedFile(undefined);
        setCompressionProgress(undefined);
    };

    return (
        <Dialog open={show} onClose={onClose} scroll="body">
            <DialogTitle>{t("attachments.add")}</DialogTitle>
            <DialogContent>
                <Box sx={{ padding: 1, display: "flex", justifyContent: "center" }}>
                    {!selectedFile ? (
                        <img style={{ ...previewImageStyle, width: "100%" }} src={placeholderImg} alt="placeholder" />
                    ) : selectedFile.mime_type === PDF_MIME_TYPE ? (
                        <PictureAsPdf color="action" sx={{ fontSize: 128 }} />
                    ) : (
                        <img style={previewImageStyle} src={selectedFile.content} alt="" />
                    )}
                </Box>
                {compressionProgress !== undefined && (
                    <>
                        <Box sx={{ display: "flex", alignItems: "center" }}>
                            <Box sx={{ width: "100%", mr: 1 }}>
                                <LinearProgress variant="determinate" value={compressionProgress} />
                            </Box>
                            <Box sx={{ minWidth: 35 }}>
                                <Typography
                                    variant="body2"
                                    color="textSecondary"
                                >{`${compressionProgress}%`}</Typography>
                            </Box>
                        </Box>
                        <Alert severity="info">{t("images.compressing")}</Alert>
                    </>
                )}

                {selectedFile && (
                    <TextField
                        name="filename"
                        label={t("images.filename")}
                        fullWidth
                        variant="standard"
                        value={selectedFile.filename}
                        onChange={onFilenameChange}
                    />
                )}

                {error && <Alert severity="error">{error}</Alert>}
            </DialogContent>

            <DialogActions>
                <label htmlFor="btn-upload">
                    <input
                        id="btn-upload"
                        name="btn-upload"
                        style={{ display: "none" }}
                        type="file"
                        accept={`image/*,${PDF_MIME_TYPE}`}
                        onChange={selectFile}
                    />
                    <Button component="span">{t("attachments.chooseFile")}</Button>
                </label>

                <Button color="primary" onClick={upload} disabled={!selectedFile?.filename}>
                    {t("common.add")}
                </Button>
            </DialogActions>
        </Dialog>
    );
};

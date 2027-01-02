import { api } from "@/core/api";
import { useAppDispatch, useAppSelector } from "@/store";
import { selectTransactionFiles, wipFileDeleted } from "@abrechnung/redux";
import { FileAttachment, Transaction } from "@abrechnung/types";
import { PDF_MIME_TYPE, attachmentDownloadName } from "@abrechnung/utils";
import { Delete, Download, OpenInNew, PictureAsPdf } from "@mui/icons-material";
import {
    Button,
    ButtonBase,
    Dialog,
    DialogActions,
    DialogContent,
    DialogTitle,
    Grid,
    ImageList,
    ImageListItem,
    ImageListItemBar,
} from "@mui/material";
import React, { useEffect, useState } from "react";
import { toast } from "react-toastify";
import { useTranslation } from "react-i18next";

type Attachment = {
    meta: FileAttachment;
    objectUrl: string;
};

const useAttachments = ({ groupId, transaction }: { groupId: number; transaction: Transaction }) => {
    const storeAttachments = useAppSelector((state) => selectTransactionFiles(state, groupId, transaction.id));
    // map of file id to blob object url
    const [attachments, setAttachments] = useState<Attachment[]>([]);

    useEffect(() => {
        const fetchAttachments = async () => {
            const atts = await Promise.all(
                storeAttachments.map(async (attachment): Promise<Attachment | null> => {
                    if (attachment.type === "new") {
                        // browsers refuse to open data urls in a new tab, therefore convert them to object urls
                        const blob = await (await fetch(attachment.content)).blob();
                        return { meta: attachment, objectUrl: URL.createObjectURL(blob) };
                    }
                    if (attachment.blob_id == null) {
                        return null;
                    }
                    const objectUrl = await api.fetchFile(attachment.id, attachment.blob_id);
                    return { meta: attachment, objectUrl };
                })
            );
            setAttachments(atts.filter((a) => a != null));
        };

        fetchAttachments().catch((err) => {
            toast.error(`Error loading file: ${err}`);
        });
    }, [storeAttachments]);

    return attachments;
};

export interface FileGalleryProps {
    groupId: number;
    transaction: Transaction;
}

// keep the aspect ratio of the image, but never grow beyond the dialog / viewport
const previewImageStyle: React.CSSProperties = {
    display: "block",
    maxWidth: "100%",
    maxHeight: "70vh",
    width: "auto",
    height: "auto",
    objectFit: "contain",
};

export const FileGallery: React.FC<FileGalleryProps> = ({ groupId, transaction }) => {
    const { t } = useTranslation();
    const dispatch = useAppDispatch();
    const [shownAttachment, setShownAttachment] = useState<Attachment | null>(null);

    const attachments = useAttachments({
        groupId,
        transaction,
    });

    const deleteFile = (attachment: Attachment) => {
        dispatch(wipFileDeleted({ groupId, transactionId: transaction.id, fileId: attachment.meta.id }));
        setShownAttachment(null);
    };

    return (
        <>
            <ImageList sx={{ padding: 1 }} cols={3} rowHeight={150} gap={4}>
                {attachments.map((attachment) => (
                    <ImageListItem key={attachment.meta.id}>
                        {attachment.meta.mime_type === PDF_MIME_TYPE ? (
                            <ButtonBase
                                onClick={() => setShownAttachment(attachment)}
                                aria-label={attachment.meta.filename}
                                sx={{ height: "100%", backgroundColor: "action.hover" }}
                            >
                                <PictureAsPdf color="action" sx={{ fontSize: 64 }} />
                            </ButtonBase>
                        ) : (
                            <img
                                style={{ cursor: "pointer" }}
                                onClick={() => setShownAttachment(attachment)}
                                src={attachment.objectUrl}
                                alt={attachment.meta.filename}
                                loading="lazy"
                            />
                        )}
                        <ImageListItemBar
                            title={attachment.meta.filename}
                            sx={{
                                background:
                                    "linear-gradient(to top, rgba(0,0,0,0.7) 0%, " +
                                    "rgba(0,0,0,0.3) 70%, rgba(0,0,0,0) 100%)",
                            }}
                        />
                    </ImageListItem>
                ))}
            </ImageList>
            <Dialog open={shownAttachment != null} onClose={() => setShownAttachment(null)} scroll="body">
                {shownAttachment && <DialogTitle>{shownAttachment.meta.filename}</DialogTitle>}

                <DialogContent>
                    <Grid
                        container
                        sx={{
                            justifyContent: "center",
                            alignItems: "center",
                            position: "relative",
                        }}
                    >
                        {shownAttachment &&
                            (shownAttachment.meta.mime_type === PDF_MIME_TYPE ? (
                                <PictureAsPdf color="action" sx={{ fontSize: 128 }} />
                            ) : (
                                <img
                                    style={previewImageStyle}
                                    src={shownAttachment.objectUrl}
                                    alt={shownAttachment.meta.filename}
                                    loading="lazy"
                                />
                            ))}
                    </Grid>
                </DialogContent>
                <DialogActions>
                    {shownAttachment?.meta.mime_type === PDF_MIME_TYPE && (
                        <Button
                            startIcon={<OpenInNew />}
                            href={shownAttachment.objectUrl}
                            target="_blank"
                            rel="noopener"
                        >
                            {t("attachments.open")}
                        </Button>
                    )}
                    {shownAttachment && (
                        <Button
                            startIcon={<Download />}
                            href={shownAttachment.objectUrl}
                            download={attachmentDownloadName(
                                shownAttachment.meta.filename,
                                shownAttachment.meta.mime_type
                            )}
                        >
                            {t("attachments.download")}
                        </Button>
                    )}
                    {transaction.is_wip && (
                        <Button
                            startIcon={<Delete />}
                            onClick={() => shownAttachment && deleteFile(shownAttachment)}
                            variant="outlined"
                            color="error"
                        >
                            {t("common.delete")}
                        </Button>
                    )}
                </DialogActions>
            </Dialog>
        </>
    );
};

/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* oxlint-disable */
import type { SelectableAccount } from "./SelectableAccount";
export type GroupPreview = {
    id: number;
    is_already_member: boolean;
    name: string;
    description: string;
    currency_identifier: string;
    terms: string;
    created_at: string;
    invite_single_use: boolean;
    invite_valid_until: string | null;
    invite_description: string;
    selectable_accounts: Array<SelectableAccount>;
};

/** The look of a text box and its box of rows, matching the page's cards; an invalid one keeps the SDK's red edge. */
const box = "rounded-lg border border-input bg-card-elevated px-3 font-sans text-sm text-foreground data-[invalid]:border-destructive";
export const input = `h-11 w-full ${box}`;
export const textarea = `min-h-24 w-full py-2 ${box}`;
/** A form's fields, stacked. */
export const stack = "flex flex-col gap-4";

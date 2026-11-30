/** The line under a disabled button that says what is missing; give the button `aria-describedby={id}` while it shows. */
export function Needs({ id, text }: { id: string; text: string | null }) {
  return text ? <p id={id} className="m-0 font-sans text-sm text-muted-foreground">{text}</p> : null;
}

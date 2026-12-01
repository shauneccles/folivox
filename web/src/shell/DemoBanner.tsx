import { copy } from "../copy";

/** Says plainly that the page is answering itself: nothing is sent anywhere and nothing is read aloud for real. */
export function DemoBanner() {
  return (
    <p role="note" className="m-0 border-b border-border bg-accent-soft px-4 py-2 text-center text-sm text-foreground">
      {copy.demo}
    </p>
  );
}

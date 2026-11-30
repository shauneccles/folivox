import { useEffect } from "react";
import { copy } from "../copy";

/** Shows `text` as the tab's title while it isn't null; when it goes back to null, or the component goes, the title is
 *  the app's own again. A hook that has only ever had null leaves the title alone, so a row that isn't running can't
 *  overwrite the one that is. */
export function useTabTitle(text: string | null): void {
  useEffect(() => {
    if (text === null) return;
    document.title = text;
    return () => { document.title = copy.title; };
  }, [text]);
}

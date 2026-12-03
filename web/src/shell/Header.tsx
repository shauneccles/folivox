import { Menu, MenuContent, MenuGroup, MenuGroupLabel, MenuItem, MenuItemIndicator, MenuRadioGroup, MenuRadioItem, MenuSeparator, MenuTrigger } from "@ui-sdk/react/menu";
import { usePreference } from "@ui-sdk/react/preferences";
import { CLASSIC, PEOPLE, QUEUE, VOICE_CHECK } from "../routes";
import { copy } from "../copy";
import type { Me } from "../api/types";
import { colorScheme } from "./scheme";
import { ThemeToggle } from "./ThemeToggle";

type Page = "studio" | "people" | "queue" | "voices";
const HASHES: Record<Page, string> = { studio: "", people: PEOPLE, queue: QUEUE, voices: VOICE_CHECK };
const PAGES: Page[] = ["studio", "people", "queue", "voices"];
const SCHEMES = ["system", "light", "dark"] as const;

/** The ✓ beside the chosen menu item (not the Tick checkbox). */
const Chosen = () => (
  <MenuItemIndicator>
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m5 12 5 5 9-10" /></svg>
  </MenuItemIndicator>
);

function OwnerMenu({ name, page }: { name: string; page: Page }) {
  const { value: scheme } = usePreference(colorScheme);
  return (
    <Menu>
      <MenuTrigger className="inline-flex items-center gap-1 font-semibold max-sm:h-11">
        {name}
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </MenuTrigger>
      <MenuContent align="end">
        <MenuRadioGroup value={page} onValueChange={(next) => { window.location.hash = HASHES[next as Page]; }}>
          {PAGES.map((p) => (
            <MenuRadioItem key={p} value={p} closeOnSelect><Chosen />{copy.menu[p]}</MenuRadioItem>
          ))}
        </MenuRadioGroup>
        <MenuSeparator />
        <MenuGroup>
          <MenuGroupLabel>{copy.menu.appearance}</MenuGroupLabel>
          <MenuRadioGroup value={scheme} onValueChange={(next, details) => colorScheme.set(next as (typeof SCHEMES)[number], { reason: "press", event: details.event })}>
            {SCHEMES.map((s) => (
              <MenuRadioItem key={s} value={s}><Chosen />{copy.scheme[s]}</MenuRadioItem>
            ))}
          </MenuRadioGroup>
        </MenuGroup>
        <MenuSeparator />
        <MenuItem value="classic" onSelect={() => { window.location.assign(CLASSIC); }}>{copy.menu.classic}</MenuItem>
      </MenuContent>
    </Menu>
  );
}

function Wordmark() {
  return (
    <span className="inline-flex items-center gap-2 font-serif text-[1.375rem] font-semibold tracking-tight sm:text-[1.625rem]">
      <svg viewBox="0 0 24 24" className="size-[22px] text-primary" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M5 19c0-8 4-14 15-14 0 9-5 14-13 14" />
        <path d="M5 19c3-4 6-7 10-9" />
      </svg>
      {copy.title}
    </span>
  );
}

/** On the studio page the wordmark is the page's heading, with the tagline under it; on the owner pages, which have headings of their own, it links back to the studio. */
export function Header({ me, page = "studio" }: { me: Me; page?: Page }) {
  const brand = page !== "studio";
  const owner = me.role === "owner";
  return (
    <header className={`mb-6 ${brand ? "border-b border-border" : ""}`}>
      <div className={`mx-auto flex items-center gap-3 px-4 pt-4 sm:pt-7 ${brand ? "max-w-[1040px] pb-4" : "max-w-[712px]"}`}>
        {brand ? (
          <a className="text-inherit no-underline" href="#"><Wordmark /></a>
        ) : (
          <h1 className="m-0"><Wordmark /></h1>
        )}
        <div className="ml-auto flex items-center gap-2 text-sm">
          {owner ? <OwnerMenu name={me.name} page={page} /> : (
            <>
              <span className="text-muted-foreground">{me.name}</span>
              <ThemeToggle />
            </>
          )}
        </div>
      </div>
      {brand ? null : <p className="mx-auto mt-0.5 max-w-[712px] px-4 text-[0.9375rem] text-muted-foreground">{copy.tagline}</p>}
    </header>
  );
}

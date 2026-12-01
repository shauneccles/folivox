import { Menu, MenuContent, MenuGroup, MenuGroupLabel, MenuItem, MenuItemIndicator, MenuRadioGroup, MenuRadioItem, MenuSeparator, MenuTrigger } from "@ui-sdk/react/menu";
import { usePreference } from "@ui-sdk/react/preferences";
import { CLASSIC } from "../routes";
import { copy } from "../copy";
import { colorScheme } from "./scheme";

const SCHEMES = ["system", "light", "dark"] as const;

const Tick = () => (
  <MenuItemIndicator>
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m5 12 5 5 9-10" /></svg>
  </MenuItemIndicator>
);

function StudioMenu() {
  const { value: scheme } = usePreference(colorScheme);
  return (
    <Menu>
      <MenuTrigger className="inline-flex items-center gap-1 font-semibold max-sm:h-11">
        {copy.menu.label}
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </MenuTrigger>
      <MenuContent align="end">
        <MenuGroup>
          <MenuGroupLabel>{copy.menu.appearance}</MenuGroupLabel>
          <MenuRadioGroup value={scheme} onValueChange={(next, details) => colorScheme.set(next as (typeof SCHEMES)[number], { reason: "press", event: details.event })}>
            {SCHEMES.map((s) => (
              <MenuRadioItem key={s} value={s}><Tick />{copy.scheme[s]}</MenuRadioItem>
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

/** The wordmark is the page's heading, with the tagline under it; the menu holds the appearance and the classic studio. */
export function Header() {
  return (
    <header className="mb-6">
      <div className="mx-auto flex max-w-[712px] items-center gap-3 px-4 pt-4 sm:pt-7">
        <h1 className="m-0"><Wordmark /></h1>
        <div className="ml-auto flex items-center gap-2 text-sm">
          <StudioMenu />
        </div>
      </div>
      <p className="mx-auto mt-0.5 max-w-[712px] px-4 text-[0.9375rem] text-muted-foreground">{copy.tagline}</p>
    </header>
  );
}
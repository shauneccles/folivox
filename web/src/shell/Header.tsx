import { Menu, MenuContent, MenuItem, MenuTrigger } from "@ui-sdk/react/menu";
import { CLASSIC, PEOPLE, QUEUE } from "../routes";
import { copy } from "../copy";
import type { Me } from "../api/types";

/** The name links back to the studio, and shows only where the page has no heading of its own saying it. */
export function Header({ me, brand = false }: { me: Me; brand?: boolean }) {
  return (
    <header>
      {brand ? <a className="brand" href="#">{copy.title}</a> : <span />}
      {me.role === "owner" ? (
        <Menu>
          <MenuTrigger>{me.name}</MenuTrigger>
          <MenuContent>
            <MenuItem value="people" onSelect={() => { window.location.hash = PEOPLE; }}>{copy.menu.people}</MenuItem>
            <MenuItem value="queue" onSelect={() => { window.location.hash = QUEUE; }}>{copy.menu.queue}</MenuItem>
            <MenuItem value="classic" onSelect={() => { window.location.assign(CLASSIC); }}>{copy.menu.classic}</MenuItem>
          </MenuContent>
        </Menu>
      ) : (
        <span>{me.name}</span>
      )}
    </header>
  );
}

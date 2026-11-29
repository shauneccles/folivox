import { Menu, MenuContent, MenuItem, MenuTrigger } from "@ui-sdk/react/menu";
import { copy } from "../copy";
import type { Me } from "../api/types";

export function Header({ me }: { me: Me }) {
  return (
    <header>
      <a href="#/" className="brand">{copy.title}</a>
      <Menu>
        <MenuTrigger>{me.name}</MenuTrigger>
        <MenuContent>
          {me.role === "owner" && (
            <>
              <MenuItem value="people" onSelect={() => { window.location.hash = "#/people"; }}>{copy.menu.people}</MenuItem>
              <MenuItem value="queue" onSelect={() => { window.location.hash = "#/queue"; }}>{copy.menu.queue}</MenuItem>
              <MenuItem value="classic" onSelect={() => { window.location.assign("/classic"); }}>{copy.menu.classic}</MenuItem>
            </>
          )}
        </MenuContent>
      </Menu>
    </header>
  );
}

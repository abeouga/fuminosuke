import { useEffect, useRef } from "react";

const MENU_OPENED = "single-open-menu:opened";

/**
 * Keeps at most one of the screen's menus open. When the menu `id` opens it tells the
 * others, and it closes itself when another menu opens. Menus that are opened from the
 * keyboard get no pointerdown elsewhere, so a click-outside rule alone is not enough.
 */
export function useSingleOpenMenu(id: string, open: boolean, close: () => void) {
  const closeRef = useRef(close);
  closeRef.current = close;
  useEffect(() => {
    if (!open) return;
    document.dispatchEvent(new CustomEvent<string>(MENU_OPENED, { detail: id }));
    const closeWhenOtherOpens = (event: Event) => {
      if ((event as CustomEvent<string>).detail !== id) closeRef.current();
    };
    document.addEventListener(MENU_OPENED, closeWhenOtherOpens);
    return () => document.removeEventListener(MENU_OPENED, closeWhenOtherOpens);
  }, [id, open]);
}

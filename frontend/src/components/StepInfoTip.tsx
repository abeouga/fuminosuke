import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { FiInfo } from "react-icons/fi";

/** Focus from the keyboard shows the text; focus from a press is left to the press. */
function focusVisible(element: Element) {
  try { return element.matches(":focus-visible"); } catch { return true; }
}

/**
 * The 「i」 beside a step button. A mouse or pen shows the text on hover and keyboard focus shows it
 * too; a press opens it until it is pressed again or the page is pressed elsewhere (a touch
 * screen has no hover). The text is placed on the page, not inside the step row, so the row's
 * frame and its horizontal scroll on a phone never cut it off.
 */
export function StepInfoTip({ label, text }: { label: string; text: string }) {
  const id = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const bubbleRef = useRef<HTMLSpanElement>(null);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [position, setPosition] = useState<CSSProperties>({ visibility: "hidden" });
  const open = hovered || focused || pinned;

  const place = useCallback(() => {
    const button = buttonRef.current?.getBoundingClientRect();
    const bubble = bubbleRef.current;
    if (!button || !bubble) return;
    const margin = 8;
    const width = bubble.offsetWidth;
    const left = Math.min(Math.max(margin, button.left + button.width / 2 - width / 2), window.innerWidth - width - margin);
    setPosition({ top: button.bottom + 8, left });
  }, []);

  useLayoutEffect(() => {
    if (!open) { setPosition({ visibility: "hidden" }); return; }
    place();
  }, [open, place]);

  useEffect(() => {
    if (!open) return;
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => { window.removeEventListener("scroll", place, true); window.removeEventListener("resize", place); };
  }, [open, place]);

  useEffect(() => {
    if (!pinned) return;
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent) {
        if (event.key === "Escape") setPinned(false);
        return;
      }
      if (!buttonRef.current?.contains(event.target as Node)) setPinned(false);
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("pointerdown", close); document.removeEventListener("keydown", close); };
  }, [pinned]);

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className="step-info-button"
        aria-label={`「${label}」の説明`}
        aria-expanded={open}
        aria-describedby={open ? id : undefined}
        onPointerEnter={(event) => { if (event.pointerType !== "touch") setHovered(true); }}
        onPointerLeave={(event) => { if (event.pointerType !== "touch") setHovered(false); }}
        onFocus={(event) => setFocused(focusVisible(event.currentTarget))}
        onBlur={() => setFocused(false)}
        onClick={() => { setPinned((current) => !current); setFocused(false); setHovered(false); }}
      >
        <FiInfo aria-hidden="true" focusable="false" />
      </button>
      {open && createPortal(
        <span ref={bubbleRef} id={id} role="tooltip" className="step-info-bubble" style={position}>{text}</span>,
        document.body,
      )}
    </>
  );
}

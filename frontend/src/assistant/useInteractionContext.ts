import { useRef } from "react";

/** The epoch also distinguishes A -> B -> A, not just equal values. */
export function useInteractionContext(selectionKey: string) {
  const previous = useRef({ selectionKey, selectionEpoch: 0 });
  if (previous.current.selectionKey !== selectionKey) {
    previous.current.selectionKey = selectionKey;
    previous.current.selectionEpoch += 1;
  }
  return { selectionEpoch: previous.current.selectionEpoch };
}

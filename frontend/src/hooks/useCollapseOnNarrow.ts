import { useEffect, useRef } from "react";

export const DRAWER_BREAKPOINT = 1024;

/** Calls `collapse` once each time the window shrinks below the drawer breakpoint. */
export function useCollapseOnNarrow(collapse: () => void) {
  const callback = useRef(collapse);
  callback.current = collapse;
  useEffect(() => {
    let narrow = window.innerWidth < DRAWER_BREAKPOINT;
    const onResize = () => {
      const next = window.innerWidth < DRAWER_BREAKPOINT;
      if (next && !narrow) callback.current();
      narrow = next;
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
}

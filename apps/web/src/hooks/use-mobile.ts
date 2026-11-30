import * as React from 'react';

const MOBILE_BREAKPOINT = 768;

export function useIsMobile(onDesktop?: () => void) {
  const [isMobile, setIsMobile] = React.useState(
    () => window.matchMedia(`(max-width: ${MOBILE_BREAKPOINT - 1}px)`).matches,
  );

  React.useEffect(() => {
    const mql = window.matchMedia(`(max-width: ${MOBILE_BREAKPOINT - 1}px)`);
    const onChange = () => {
      setIsMobile(mql.matches);
      if (!mql.matches) onDesktop?.();
    };
    mql.addEventListener('change', onChange);
    return () => mql.removeEventListener('change', onChange);
  }, [onDesktop]);

  return isMobile;
}

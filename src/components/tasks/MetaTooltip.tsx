import { ReactNode, forwardRef, useState, useRef, useEffect } from 'react';
import { createPortal } from 'react-dom';

interface MetaTooltipProps {
  label: string;
  children: ReactNode;
  className?: string;
}

export const MetaTooltip = forwardRef<HTMLDivElement, MetaTooltipProps>(
  ({ label, children, className }, _ref) => {
    const [show, setShow] = useState(false);
    const [pos, setPos] = useState({ top: 0, left: 0 });
    const innerRef = useRef<HTMLDivElement>(null);
    const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

    const elRef = innerRef;

    const handleEnter = () => {
      timerRef.current = setTimeout(() => {
        if (elRef.current) {
          const rect = elRef.current.getBoundingClientRect();
          setPos({
            top: rect.top - 4,
            left: rect.left + rect.width / 2,
          });
          setShow(true);
        }
      }, 400);
    };

    const handleLeave = () => {
      if (timerRef.current) clearTimeout(timerRef.current);
      setShow(false);
    };

    useEffect(() => {
      return () => {
        if (timerRef.current) clearTimeout(timerRef.current);
      };
    }, []);

    return (
      <div
        ref={elRef}
        className={className}
        onMouseEnter={handleEnter}
        onMouseLeave={handleLeave}
      >
        {children}
        {show &&
          createPortal(
            <div
              className="fixed z-[9999] px-2 py-1 rounded-md text-xs whitespace-nowrap bg-popover text-popover-foreground border shadow-md pointer-events-none animate-in fade-in-0 zoom-in-95 duration-150"
              style={{
                top: pos.top,
                left: pos.left,
                transform: 'translate(-50%, -100%)',
              }}
            >
              {label}
            </div>,
            document.body
          )}
      </div>
    );
  }
);

MetaTooltip.displayName = 'MetaTooltip';

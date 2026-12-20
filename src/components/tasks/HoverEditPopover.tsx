import { useState, useRef, useEffect, ReactNode, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { cn } from '@/lib/utils';

interface HoverEditPopoverProps {
  trigger: ReactNode;
  /** Popover content. Pass a function to receive a `close()` callback (e.g. to
   *  dismiss after a selection). Closing matters because the portal is
   *  `position: fixed` at open-time coords — if it stays open while the list
   *  re-sorts (picking Tomorrow/Next week moves the row), it's left stranded. */
  children: ReactNode | ((close: () => void) => ReactNode);
  className?: string;
  delayMs?: number;
  side?: 'top' | 'bottom';
}

export function HoverEditPopover({
  trigger,
  children,
  className,
  delayMs = 300,
  side = 'bottom',
}: HoverEditPopoverProps) {
  const [isOpen, setIsOpen] = useState(false);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const closeTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{ top: number; left: number }>({ top: 0, left: 0 });

  const clearAllTimeouts = useCallback(() => {
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }
    if (closeTimeoutRef.current) {
      clearTimeout(closeTimeoutRef.current);
      closeTimeoutRef.current = null;
    }
  }, []);

  const updatePosition = useCallback(() => {
    if (!containerRef.current) return;
    const rect = containerRef.current.getBoundingClientRect();
    const viewportHeight = window.innerHeight;
    const spaceBelow = viewportHeight - rect.bottom;
    const shouldFlip = side === 'bottom' && spaceBelow < 200;

    setPosition({
      top: shouldFlip ? rect.top - 8 : rect.bottom + 4,
      left: rect.left + rect.width / 2,
    });
  }, [side]);

  const open = useCallback(() => {
    updatePosition();
    setIsOpen(true);
  }, [updatePosition]);

  const handleMouseEnter = () => {
    clearAllTimeouts();
    timeoutRef.current = setTimeout(open, delayMs);
  };

  const isFormElementFocusedInside = useCallback(() => {
    const active = document.activeElement;
    return popoverRef.current?.contains(active) ?? false;
  }, []);

  const handleMouseLeave = () => {
    clearAllTimeouts();
    closeTimeoutRef.current = setTimeout(() => {
      if (isFormElementFocusedInside()) return;
      setIsOpen(false);
    }, 150);
  };

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    e.preventDefault();
    clearAllTimeouts();
    if (isOpen) {
      setIsOpen(false);
    } else {
      open();
    }
  };

  const close = useCallback(() => {
    clearAllTimeouts();
    setIsOpen(false);
  }, [clearAllTimeouts]);

  const handlePopoverEnter = () => {
    clearAllTimeouts();
  };

  const handlePopoverLeave = () => {
    clearAllTimeouts();
    closeTimeoutRef.current = setTimeout(() => {
      if (isFormElementFocusedInside()) return;
      setIsOpen(false);
    }, 100);
  };

  // Close on click outside
  useEffect(() => {
    if (!isOpen) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (
        containerRef.current && !containerRef.current.contains(e.target as Node) &&
        popoverRef.current && !popoverRef.current.contains(e.target as Node)
      ) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isOpen]);

  // When a form element inside loses focus, check if mouse is outside and close if so
  useEffect(() => {
    if (!isOpen || !popoverRef.current) return;
    const handleFocusOut = (e: FocusEvent) => {
      // relatedTarget is where focus is going — if it's still inside, do nothing
      if (popoverRef.current?.contains(e.relatedTarget as Node)) return;
      if (containerRef.current?.contains(e.relatedTarget as Node)) return;
      // Schedule a close check; mouseenter will cancel if mouse is over popover
      closeTimeoutRef.current = setTimeout(() => {
        setIsOpen(false);
      }, 200);
    };
    const el = popoverRef.current;
    el.addEventListener('focusout', handleFocusOut);
    return () => el.removeEventListener('focusout', handleFocusOut);
  }, [isOpen]);

  useEffect(() => {
    return () => clearAllTimeouts();
  }, [clearAllTimeouts]);

  // After the popover renders, clamp its horizontal position to stay within viewport
  useEffect(() => {
    if (!isOpen || !popoverRef.current) return;
    const rect = popoverRef.current.getBoundingClientRect();
    const vw = window.innerWidth;
    const margin = 8;
    if (rect.right > vw - margin) {
      setPosition(prev => ({ ...prev, left: prev.left - (rect.right - (vw - margin)) }));
    } else if (rect.left < margin) {
      setPosition(prev => ({ ...prev, left: prev.left + (margin - rect.left) }));
    }
  }, [isOpen]);

  const shouldFlip = side === 'bottom' && position.top < (containerRef.current?.getBoundingClientRect().bottom ?? 0);

  return (
    <div
      ref={containerRef}
      className="relative inline-flex"
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      onClick={handleClick}
    >
      {trigger}
      {isOpen &&
        createPortal(
          <div
            ref={popoverRef}
            className={cn(
              'fixed z-[9999] min-w-[160px] rounded-lg border bg-popover p-2 shadow-lg animate-fade-in',
              className
            )}
            style={{
              top: shouldFlip ? undefined : position.top,
              bottom: shouldFlip ? `${window.innerHeight - position.top}px` : undefined,
              left: position.left,
              transform: 'translateX(-50%)',
            }}
            onClick={(e) => e.stopPropagation()}
            onMouseEnter={handlePopoverEnter}
            onMouseLeave={handlePopoverLeave}
          >
            {typeof children === 'function' ? children(close) : children}
          </div>,
          document.body
        )}
    </div>
  );
}

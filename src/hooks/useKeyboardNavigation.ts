import { useEffect, useCallback, useState } from 'react';

interface UseKeyboardNavigationOptions {
  items: { id: string }[];
  onSelect?: (id: string) => void;
  onEdit?: (id: string) => void;
  onComplete?: (id: string) => void;
  enabled?: boolean;
}

export function useKeyboardNavigation({
  items,
  onSelect,
  onEdit,
  onComplete,
  enabled = true,
}: UseKeyboardNavigationOptions) {
  const [focusedIndex, setFocusedIndex] = useState(-1);
  const [isNavigating, setIsNavigating] = useState(false);

  const focusedId = items[focusedIndex]?.id || null;

  const handleKeyDown = useCallback(
    (e: KeyboardEvent) => {
      if (!enabled || items.length === 0) return;

      // Check if user is typing in an input
      const target = e.target as HTMLElement;
      if (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable) {
        return;
      }

      switch (e.key) {
        case 'ArrowDown':
        case 'j':
          e.preventDefault();
          setIsNavigating(true);
          setFocusedIndex((prev) => (prev < items.length - 1 ? prev + 1 : 0));
          break;
        case 'ArrowUp':
        case 'k':
          e.preventDefault();
          setIsNavigating(true);
          setFocusedIndex((prev) => (prev > 0 ? prev - 1 : items.length - 1));
          break;
        case 'Enter':
        case 'e':
          if (focusedIndex >= 0 && onEdit) {
            e.preventDefault();
            onEdit(items[focusedIndex].id);
          }
          break;
        case ' ':
        case 'x':
          if (focusedIndex >= 0 && onComplete) {
            e.preventDefault();
            onComplete(items[focusedIndex].id);
          }
          break;
        case 'Escape':
          setIsNavigating(false);
          setFocusedIndex(-1);
          break;
        case '1':
          if (focusedIndex >= 0 && onSelect) {
            onSelect(items[focusedIndex].id);
          }
          break;
      }
    },
    [enabled, items, focusedIndex, onEdit, onComplete, onSelect]
  );

  useEffect(() => {
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [handleKeyDown]);

  return {
    focusedIndex,
    focusedId,
    isNavigating,
    setFocusedIndex,
    setIsNavigating,
  };
}

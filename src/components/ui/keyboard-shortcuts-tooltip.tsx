import { useState } from 'react';
import { Keyboard } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import { motion, AnimatePresence } from 'framer-motion';

const shortcuts = [
  { keys: ['J', 'K'], description: 'Navigate tasks' },
  { keys: ['Space'], description: 'Complete task' },
  { keys: ['E'], description: 'Edit task details' },
  { keys: ['N'], description: 'New task' },
  { keys: ['Esc'], description: 'Close panel/modal' },
];

export function KeyboardShortcutsTooltip() {
  const [open, setOpen] = useState(false);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="h-9 w-9 text-muted-foreground hover:text-foreground"
        >
          <Keyboard className="h-4 w-4" />
        </Button>
      </PopoverTrigger>
      <PopoverContent 
        side="bottom" 
        align="end" 
        className="w-64 p-0 overflow-hidden"
      >
        <AnimatePresence>
          <motion.div
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
            transition={{ duration: 0.15 }}
          >
            <div className="px-4 py-3 border-b border-border bg-secondary/30">
              <h4 className="text-sm font-semibold text-foreground">Keyboard Shortcuts</h4>
              <p className="text-xs text-muted-foreground">Navigate faster with keys</p>
            </div>
            <div className="p-2 space-y-1">
              {shortcuts.map((shortcut, index) => (
                <motion.div
                  key={shortcut.description}
                  initial={{ opacity: 0, x: -10 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ duration: 0.15, delay: index * 0.03 }}
                  className="flex items-center justify-between px-2 py-1.5 rounded-md hover:bg-secondary/50 transition-colors"
                >
                  <span className="text-sm text-muted-foreground">{shortcut.description}</span>
                  <div className="flex items-center gap-1">
                    {shortcut.keys.map((key, i) => (
                      <span key={i}>
                        <kbd className="px-1.5 py-0.5 text-xs font-mono bg-secondary border border-border rounded shadow-sm">
                          {key}
                        </kbd>
                        {i < shortcut.keys.length - 1 && (
                          <span className="text-muted-foreground mx-0.5">/</span>
                        )}
                      </span>
                    ))}
                  </div>
                </motion.div>
              ))}
            </div>
          </motion.div>
        </AnimatePresence>
      </PopoverContent>
    </Popover>
  );
}

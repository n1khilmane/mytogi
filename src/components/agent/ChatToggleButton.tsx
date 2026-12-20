import { Sparkles } from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip';

interface ChatToggleButtonProps {
  isOpen: boolean;
  onClick: () => void;
  pendingCount?: number;
}

export function ChatToggleButton({ isOpen, onClick, pendingCount = 0 }: ChatToggleButtonProps) {
  if (isOpen) return null;

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          onClick={onClick}
          className={cn(
            'fixed bottom-6 right-6 z-50 h-11 w-11 rounded-xl',
            'bg-togi-violet text-white shadow-lg shadow-togi-violet/20',
            'hover:shadow-xl hover:shadow-togi-violet/30 hover:scale-105',
            'active:scale-95 transition-all duration-200',
            'flex items-center justify-center',
          )}
        >
          <Sparkles className="w-[18px] h-[18px]" />
          {pendingCount > 0 && (
            <span className="absolute -top-1 -right-1 h-4 w-4 rounded-full bg-red-500 text-white text-[10px] flex items-center justify-center font-medium ring-2 ring-background">
              {pendingCount}
            </span>
          )}
        </button>
      </TooltipTrigger>
      <TooltipContent side="left" className="text-xs">
        AI Assistant
      </TooltipContent>
    </Tooltip>
  );
}

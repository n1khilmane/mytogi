import { cn } from '@/lib/utils';
import { LucideIcon } from 'lucide-react';

interface StatsCardProps {
  title: string;
  value: string | number;
  subtitle?: string;
  icon: LucideIcon;
  trend?: {
    value: number;
    isPositive: boolean;
  };
  className?: string;
  iconClassName?: string;
  compact?: boolean;
}

export function StatsCard({
  title,
  value,
  subtitle,
  icon: Icon,
  trend,
  className,
  iconClassName,
  compact = false,
}: StatsCardProps) {
  return (
    <div
      className={cn(
        'bg-card border border-border rounded-xl card-hover',
        compact ? 'p-3' : 'p-5',
        className
      )}
    >
      <div className="flex items-start justify-between">
        <div>
          <p className={cn('text-muted-foreground', compact ? 'text-xs' : 'text-sm')}>{title}</p>
          <p className={cn('font-bold text-foreground mt-0.5', compact ? 'text-lg' : 'text-2xl mt-1')}>{value}</p>
          {subtitle && <p className={cn('text-muted-foreground', compact ? 'text-[10px]' : 'text-xs mt-1')}>{subtitle}</p>}
          {trend && (
            <p
              className={cn(
                'font-medium',
                compact ? 'text-[10px] mt-1' : 'text-xs mt-2',
                trend.isPositive ? 'text-accent' : 'text-destructive'
              )}
            >
              {trend.isPositive ? '↑' : '↓'} {Math.abs(trend.value)}% vs last week
            </p>
          )}
        </div>
        <div
          className={cn(
            'rounded-lg flex items-center justify-center',
            compact ? 'w-8 h-8' : 'w-10 h-10',
            iconClassName || 'bg-secondary'
          )}
        >
          <Icon className={compact ? 'w-4 h-4' : 'w-5 h-5'} />
        </div>
      </div>
    </div>
  );
}

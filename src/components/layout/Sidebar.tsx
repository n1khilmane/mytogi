import { Link, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import togiLogo from '@/assets/togi-logo.png';
import {
  LayoutDashboard,
  Inbox,
  ListChecks,
  BarChart3,
  CalendarDays,
  Settings,
  LineChart,
  Hourglass,
  LogOut,
  Upload,
} from 'lucide-react';
import { getUiV4Enabled } from '@/components/v4/rules';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { useFeedbackAccess, useFeedbackStats } from '@/hooks/useApi';
import { useAuth } from '@/contexts/AuthContext';
import { initials } from '@/components/commitment/v14';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';

interface NavItem {
  icon: React.ElementType;
  label: string;
  value: string;
  isLink?: boolean;
  href?: string;
}

interface SidebarProps {
  activeView: string;
  onViewChange: (view: string) => void;
  expanded?: boolean;
  onExpandedChange?: (expanded: boolean) => void;
  /** UI v4 nav badges: open My commitments, open Waiting on others (amber when one is late). */
  v4Counts?: { mine: number; waiting: number; waitingLate: boolean };
  /** Account menu → "Import from CSV…" (the menu moved here from the header). */
  onImportCsv?: () => void;
}

const coreItems: NavItem[] = [
  { icon: LayoutDashboard, label: 'Dashboard', value: 'dashboard' },
  { icon: Inbox, label: 'Inbox', value: 'inbox' },
  { icon: ListChecks, label: 'Commitments', value: 'commitments' },
  { icon: CalendarDays, label: 'Calendar', value: 'calendar' },
];

// UI v4: the two list pages replace Dashboard / Inbox / Commitments (all three rendered the same board).
const coreItemsV4: NavItem[] = [
  { icon: ListChecks, label: 'My commitments', value: 'dashboard' },
  { icon: Hourglass, label: 'Waiting on others', value: 'waiting' },
  { icon: CalendarDays, label: 'Calendar', value: 'calendar' },
];

const insightItems: NavItem[] = [
  { icon: BarChart3, label: 'Analytics', value: 'analytics' },
  { icon: LineChart, label: 'Feedback', value: 'feedback-dashboard', isLink: true, href: '/dashboard/feedback' },
];

/** Avatar + name at the sidebar foot (prototype); opens Settings / Import CSV / Log out. */
function AccountMenu({ expanded, onImportCsv }: { expanded: boolean; onImportCsv?: () => void }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const name = user?.name || user?.email || 'Account';
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label="Account menu"
          title={expanded ? undefined : name}
          className={cn('mt-1 w-full flex items-center rounded-md px-2 py-2 transition-colors duration-150 hover:bg-sidebar-accent/[0.05]', expanded ? '' : 'justify-center')}
        >
          <span className="w-7 h-7 rounded-full bg-[#4560ed] text-white text-[11px] font-semibold flex items-center justify-center flex-shrink-0">{initials(user?.name, user?.email)}</span>
          <span className={cn('text-[13px] text-sidebar-foreground whitespace-nowrap transition-all duration-200', expanded ? 'opacity-100 ml-3' : 'opacity-0 w-0 ml-0 overflow-hidden')}>{name}</span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top" className="w-52">
        <DropdownMenuItem onSelect={() => navigate('/settings')}>
          <Settings className="w-4 h-4 mr-2" />
          Settings
        </DropdownMenuItem>
        {onImportCsv && (
          <DropdownMenuItem onSelect={() => onImportCsv()}>
            <Upload className="w-4 h-4 mr-2" />
            Import from CSV…
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => logout()} className="text-destructive focus:text-destructive">
          <LogOut className="w-4 h-4 mr-2" />
          Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function Sidebar({ activeView, onViewChange, expanded = false, onExpandedChange, v4Counts, onImportCsv }: SidebarProps) {
  const isExpanded = expanded;

  // Dev-SLA notifier on the Feedback nav item: rose = tickets past the 96h
  // deadline, amber = due soon. Counts are un-windowed (see feedback stats).
  // The Feedback page is team-only (FEEDBACK_TEAM_USER_IDS): hide the link and skip
  // the stats call for everyone else.
  const { data: fbAccess } = useFeedbackAccess();
  const isFeedbackTeam = fbAccess?.isTeam ?? false;
  const { data: fbStats } = useFeedbackStats(undefined, undefined, isFeedbackTeam);
  const slaOverdue = fbStats?.slaOverdue ?? 0;
  const slaCount = slaOverdue || (fbStats?.slaDueSoon ?? 0);

  const renderNavItem = (item: NavItem) => {
    const isActive = activeView === item.value;

    const content = (
      <>
        {/* Active indicator bar */}
        <span
          className={cn(
            'absolute left-0 top-1/2 -translate-y-1/2 w-[3px] rounded-r-full transition-all duration-150',
            isActive ? 'h-5 bg-sidebar-accent' : 'h-0 bg-transparent'
          )}
        />
        <item.icon
          className={cn(
            'w-[18px] h-[18px] flex-shrink-0 transition-colors duration-150',
            isActive ? 'text-sidebar-accent' : 'text-sidebar-foreground/50'
          )}
        />
        <span
          className={cn(
            'text-[13px] whitespace-nowrap transition-all duration-200',
            isExpanded ? 'opacity-100 ml-3' : 'opacity-0 w-0 ml-0 overflow-hidden',
            isActive ? 'font-semibold text-sidebar-primary' : 'font-medium text-sidebar-foreground'
          )}
        >
          {item.label}
        </span>
        {v4Counts && (item.value === 'dashboard' || item.value === 'waiting') && (item.value === 'dashboard' ? v4Counts.mine : v4Counts.waiting) > 0 && (
          <span
            title={item.value === 'dashboard' ? `${v4Counts.mine} open` : v4Counts.waitingLate ? `${v4Counts.waiting} open · some past the expected date` : `${v4Counts.waiting} open`}
            className={cn(
              'absolute rounded-full text-[9px] font-semibold leading-none px-1 py-0.5 min-w-[14px] text-center',
              item.value === 'waiting' && v4Counts.waitingLate ? 'bg-amber-100 text-amber-700' : 'bg-sidebar-accent/[0.12] text-sidebar-foreground',
              isExpanded ? 'right-3 top-1/2 -translate-y-1/2' : 'left-6 top-1'
            )}
          >
            {item.value === 'dashboard' ? v4Counts.mine : v4Counts.waiting}
          </span>
        )}
        {item.value === 'feedback-dashboard' && slaCount > 0 && (
          <span
            title={slaOverdue > 0
              ? `${slaCount} feedback ticket(s) past the fix deadline`
              : `${slaCount} feedback ticket(s) due soon`}
            className={cn(
              'absolute rounded-full text-white text-[9px] font-semibold leading-none px-1 py-0.5 min-w-[14px] text-center',
              slaOverdue > 0 ? 'bg-rose-500' : 'bg-amber-500',
              isExpanded ? 'right-3 top-1/2 -translate-y-1/2' : 'left-6 top-1'
            )}
          >
            {slaCount}
          </span>
        )}
      </>
    );

    const className = cn(
      'relative w-full flex items-center px-3 py-2 rounded-md transition-colors duration-150',
      isActive
        ? 'bg-sidebar-accent/[0.08]'
        : 'hover:bg-sidebar-accent/[0.05]'
    );

    const button = (
      <button key={item.value} onClick={() => item.isLink ? undefined : onViewChange(item.value)} className={className}>
        {content}
      </button>
    );

    const link = item.isLink && item.href ? (
      <Link key={item.value} to={item.href} className={className}>
        {content}
      </Link>
    ) : null;

    const element = link || button;

    // Wrap in tooltip when collapsed
    if (!isExpanded) {
      return (
        <Tooltip key={item.value}>
          <TooltipTrigger asChild>{element}</TooltipTrigger>
          <TooltipContent side="right" className="text-xs">{item.label}</TooltipContent>
        </Tooltip>
      );
    }

    return element;
  };

  return (
    <aside
      className={cn(
        'fixed left-0 top-0 h-screen bg-sidebar flex flex-col z-50 transition-all duration-200 border-r border-sidebar-border',
        isExpanded ? 'w-52' : 'w-14'
      )}
    >
      {/* Logo — collapse/expand control */}
      <div className={cn('flex items-center px-3 pt-3 pb-2', isExpanded ? '' : 'justify-center')}>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              onClick={() => onExpandedChange?.(!isExpanded)}
              className={cn(
                'flex items-center gap-2 rounded-md transition-colors duration-150 cursor-pointer',
                'hover:bg-sidebar-accent/[0.06]',
                isExpanded ? 'px-1.5 py-1.5' : 'p-1'
              )}
              aria-label={isExpanded ? 'Collapse navigation' : 'Expand navigation'}
            >
              <img src={togiLogo} alt="Togi" className="w-7 h-7 shrink-0 object-contain mix-blend-multiply dark:mix-blend-screen dark:invert dark:hue-rotate-180" />
              <span
                className={cn(
                  'text-[15px] font-bold tracking-tight whitespace-nowrap transition-all duration-200 lowercase text-sidebar-foreground',
                  isExpanded ? 'opacity-100' : 'opacity-0 w-0 overflow-hidden'
                )}
                style={{ fontFamily: 'system-ui, -apple-system, sans-serif' }}
              >
                togi
              </span>
            </button>
          </TooltipTrigger>
          <TooltipContent side="right" className="text-xs">
            {isExpanded ? 'Collapse navigation' : 'Expand navigation'}
          </TooltipContent>
        </Tooltip>
      </div>
      <nav className="flex-1 flex flex-col px-2 overflow-y-auto">
        <div className="flex flex-col gap-0.5">
          {(getUiV4Enabled() ? coreItemsV4 : coreItems).map(renderNavItem)}
        </div>

        {/* Insight views — separated by spacing */}
        <div className="flex flex-col gap-0.5 mt-6">
          {insightItems.filter((i) => i.value !== 'feedback-dashboard' || isFeedbackTeam).map(renderNavItem)}
        </div>
      </nav>

      {/* Settings + account — bottom-anchored (the v4 pages have no header, so the account menu lives here) */}
      <div className="px-2 pb-3">
        {renderNavItem({ icon: Settings, label: 'Settings', value: 'settings', isLink: true, href: '/settings' })}
        <AccountMenu expanded={isExpanded} onImportCsv={onImportCsv} />
      </div>
    </aside>
  );
}

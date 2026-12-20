import { useMemo } from 'react';
import { Task } from '@/types/task';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { StatsCard } from '@/components/dashboard/StatsCard';
import {
  CheckCircle2,
  Clock,
  Target,
  TrendingUp,
  Sparkles,
  Calendar,
  Flame,
  Timer,
} from 'lucide-react';
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  LineChart,
  Line,
  PieChart,
  Pie,
  Cell,
} from 'recharts';
import { useSuggestions } from '@/hooks/useApi';

interface AnalyticsDashboardProps {
  tasks: Task[];
}

export function AnalyticsDashboard({ tasks }: AnalyticsDashboardProps) {
  const { data: suggestions = [] } = useSuggestions();

  const completedTasks = tasks.filter((t) => t.status === 'completed');
  const activeTasks = tasks.filter((t) => t.status !== 'completed');

  const completedMinutes = completedTasks.reduce((sum, t) => sum + (t.estimatedMinutes || 0), 0);

  const completedToday = completedTasks.filter((t) => {
    if (!t.completedAt) return false;
    const today = new Date();
    const completed = new Date(t.completedAt);
    return (
      completed.getDate() === today.getDate() &&
      completed.getMonth() === today.getMonth() &&
      completed.getFullYear() === today.getFullYear()
    );
  }).length;

  const completionRate = tasks.length > 0
    ? Math.round((completedTasks.length / tasks.length) * 100)
    : 0;

  // Weekly activity: last 7 days, grouped by day of week
  const weeklyData = useMemo(() => {
    const DAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
    const ORDERED = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const dayMap = new Map(ORDERED.map(d => [d, { day: d, completed: 0, created: 0 }]));

    const sevenDaysAgo = new Date();
    sevenDaysAgo.setDate(sevenDaysAgo.getDate() - 7);

    tasks.forEach((task) => {
      const created = new Date(task.createdAt);
      if (created >= sevenDaysAgo) {
        const d = DAY_NAMES[created.getDay()];
        const entry = dayMap.get(d);
        if (entry) entry.created++;
      }
      if (task.completedAt) {
        const completed = new Date(task.completedAt);
        if (completed >= sevenDaysAgo) {
          const d = DAY_NAMES[completed.getDay()];
          const entry = dayMap.get(d);
          if (entry) entry.completed++;
        }
      }
    });

    return ORDERED.map(d => dayMap.get(d)!);
  }, [tasks]);

  // Monthly productivity: last 12 months
  const monthlyData = useMemo(() => {
    const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const now = new Date();

    const months = Array.from({ length: 12 }, (_, i) => {
      const d = new Date(now.getFullYear(), now.getMonth() - 11 + i, 1);
      return {
        key: `${d.getFullYear()}-${d.getMonth()}`,
        month: MONTH_NAMES[d.getMonth()],
        tasks: 0,
        focusHours: 0,
      };
    });

    const monthMap = new Map(months.map(m => [m.key, m]));

    tasks.forEach((task) => {
      if (task.completedAt) {
        const d = new Date(task.completedAt);
        const key = `${d.getFullYear()}-${d.getMonth()}`;
        const entry = monthMap.get(key);
        if (entry) {
          entry.tasks++;
          entry.focusHours += (task.estimatedMinutes || 0) / 60;
        }
      }
    });

    return months.map(m => ({ ...m, focusHours: Math.round(m.focusHours * 10) / 10 }));
  }, [tasks]);

  // Most productive day of the week
  const mostProductiveDay = useMemo(() => {
    const best = weeklyData.reduce((max, d) => d.completed > max.completed ? d : max, weeklyData[0]);
    return best.completed > 0 ? best.day : null;
  }, [weeklyData]);

  // Average estimated time per completed task (focus session proxy)
  const avgFocusMinutes = useMemo(() => {
    const withEstimates = completedTasks.filter(t => (t.estimatedMinutes ?? 0) > 0);
    if (withEstimates.length === 0) return null;
    return Math.round(withEstimates.reduce((sum, t) => sum + t.estimatedMinutes!, 0) / withEstimates.length);
  }, [completedTasks]);

  // Backlog trend: compare active tasks this week vs last week (created dates)
  const backlogTrend = useMemo(() => {
    const now = new Date();
    const oneWeekAgo = new Date(now); oneWeekAgo.setDate(now.getDate() - 7);
    const twoWeeksAgo = new Date(now); twoWeeksAgo.setDate(now.getDate() - 14);

    const thisWeekCreated = tasks.filter(t => {
      const d = new Date(t.createdAt);
      return d >= oneWeekAgo && d <= now;
    }).length;
    const lastWeekCreated = tasks.filter(t => {
      const d = new Date(t.createdAt);
      return d >= twoWeeksAgo && d < oneWeekAgo;
    }).length;

    if (lastWeekCreated === 0) return null;
    const pct = Math.round(((thisWeekCreated - lastWeekCreated) / lastWeekCreated) * 100);
    return pct;
  }, [tasks]);

  // Priority breakdown
  const priorityData = [
    { name: 'High (75-100)', value: activeTasks.filter((t) => t.priority >= 75).length, color: 'hsl(var(--priority-critical))' },
    { name: 'Medium (40-74)', value: activeTasks.filter((t) => t.priority >= 40 && t.priority < 75).length, color: 'hsl(var(--priority-medium))' },
    { name: 'Low (0-39)', value: activeTasks.filter((t) => t.priority < 40).length, color: 'hsl(var(--priority-low))' },
  ];

  // Status breakdown
  const statusData = [
    { name: 'Pending', value: tasks.filter((t) => t.status === 'pending').length, color: 'hsl(var(--togi-violet))' },
    { name: 'Scheduled', value: tasks.filter((t) => t.status === 'scheduled').length, color: 'hsl(var(--togi-sky))' },
    { name: 'Needs Attention', value: tasks.filter((t) => t.status === 'needs-attention').length, color: 'hsl(var(--destructive))' },
    { name: 'Completed', value: completedTasks.length, color: 'hsl(var(--accent))' },
  ];

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-foreground">Analytics</h1>
          <p className="text-sm text-muted-foreground">Track your productivity and task management</p>
        </div>
        <div className="flex items-center gap-2 text-sm text-muted-foreground bg-card border border-border rounded-lg px-3 py-2">
          <Calendar className="w-4 h-4" />
          <span>Last 30 days</span>
        </div>
      </div>

      {/* Top Stats Row */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <StatsCard
          title="Tasks Completed"
          value={completedTasks.length}
          subtitle={completedToday > 0 ? `${completedToday} today` : 'All time'}
          icon={CheckCircle2}
          iconClassName="bg-accent/10 text-accent"
        />
        <StatsCard
          title="Completion Rate"
          value={`${completionRate}%`}
          subtitle="Overall efficiency"
          icon={Target}
          iconClassName="bg-togi-violet/10 text-togi-violet"
        />
        <StatsCard
          title="Time Saved"
          value={`${Math.floor(completedMinutes / 60)}h`}
          subtitle="Estimated work completed"
          icon={Clock}
          iconClassName="bg-togi-sky/10 text-togi-sky"
        />
        <StatsCard
          title="AI Suggestions"
          value={suggestions.length}
          subtitle="Pending review"
          icon={Sparkles}
          iconClassName="bg-togi-amber/10 text-togi-amber"
        />
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Weekly Activity Chart */}
        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base font-semibold flex items-center gap-2">
              <TrendingUp className="w-4 h-4 text-accent" />
              Weekly Activity
            </CardTitle>
          </CardHeader>
          <CardContent>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={weeklyData} barGap={4}>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
                <XAxis
                  dataKey="day"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 12 }}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 12 }}
                  allowDecimals={false}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: 'hsl(var(--card))',
                    border: '1px solid hsl(var(--border))',
                    borderRadius: '8px',
                    boxShadow: '0 4px 12px rgba(0,0,0,0.1)',
                  }}
                  labelStyle={{ color: 'hsl(var(--foreground))' }}
                />
                <Bar dataKey="completed" fill="hsl(var(--accent))" radius={[4, 4, 0, 0]} name="Completed" />
                <Bar dataKey="created" fill="hsl(var(--togi-violet))" radius={[4, 4, 0, 0]} name="Created" />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        {/* Priority Distribution */}
        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base font-semibold flex items-center gap-2">
              <Flame className="w-4 h-4 text-destructive" />
              Priority Distribution
            </CardTitle>
          </CardHeader>
          <CardContent>
            <div className="flex items-center gap-8">
              <ResponsiveContainer width={160} height={160}>
                <PieChart>
                  <Pie
                    data={priorityData}
                    cx="50%"
                    cy="50%"
                    innerRadius={50}
                    outerRadius={70}
                    paddingAngle={4}
                    dataKey="value"
                  >
                    {priorityData.map((entry, index) => (
                      <Cell key={`cell-${index}`} fill={entry.color} />
                    ))}
                  </Pie>
                </PieChart>
              </ResponsiveContainer>
              <div className="space-y-3 flex-1">
                {priorityData.map((item) => (
                  <div key={item.name} className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <div className="w-3 h-3 rounded-full" style={{ backgroundColor: item.color }} />
                      <span className="text-sm text-muted-foreground">{item.name}</span>
                    </div>
                    <span className="text-sm font-semibold text-foreground">{item.value}</span>
                  </div>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Bottom Row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Monthly Trend */}
        <Card className="border-border lg:col-span-2">
          <CardHeader className="pb-2">
            <CardTitle className="text-base font-semibold flex items-center gap-2">
              <Timer className="w-4 h-4 text-togi-sky" />
              Monthly Productivity Trend
            </CardTitle>
          </CardHeader>
          <CardContent>
            <ResponsiveContainer width="100%" height={200}>
              <LineChart data={monthlyData}>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
                <XAxis
                  dataKey="month"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 12 }}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 12 }}
                  allowDecimals={false}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: 'hsl(var(--card))',
                    border: '1px solid hsl(var(--border))',
                    borderRadius: '8px',
                    boxShadow: '0 4px 12px rgba(0,0,0,0.1)',
                  }}
                  labelStyle={{ color: 'hsl(var(--foreground))' }}
                />
                <Line
                  type="monotone"
                  dataKey="tasks"
                  stroke="hsl(var(--accent))"
                  strokeWidth={2}
                  dot={{ fill: 'hsl(var(--accent))', strokeWidth: 0, r: 4 }}
                  activeDot={{ r: 6, fill: 'hsl(var(--accent))' }}
                  name="Tasks Completed"
                />
                <Line
                  type="monotone"
                  dataKey="focusHours"
                  stroke="hsl(var(--togi-violet))"
                  strokeWidth={2}
                  dot={{ fill: 'hsl(var(--togi-violet))', strokeWidth: 0, r: 4 }}
                  activeDot={{ r: 6, fill: 'hsl(var(--togi-violet))' }}
                  name="Focus Hours"
                />
              </LineChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        {/* Status Breakdown */}
        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base font-semibold">Task Status</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="space-y-4">
              {statusData.map((item) => (
                <div key={item.name} className="space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="text-sm text-muted-foreground">{item.name}</span>
                    <span className="text-sm font-semibold text-foreground">{item.value}</span>
                  </div>
                  <div className="h-2 bg-secondary rounded-full overflow-hidden">
                    <div
                      className="h-full rounded-full transition-all"
                      style={{
                        width: `${tasks.length > 0 ? (item.value / tasks.length) * 100 : 0}%`,
                        backgroundColor: item.color,
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Productivity Insights */}
      <Card className="border-border bg-gradient-to-br from-togi-violet/5 via-transparent to-accent/5">
        <CardHeader className="pb-2">
          <CardTitle className="text-base font-semibold flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-togi-violet" />
            AI Insights
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="p-4 bg-card/50 rounded-lg border border-border">
              <p className="text-sm text-muted-foreground mb-1">Most Productive Day</p>
              <p className="text-lg font-semibold text-foreground">
                {mostProductiveDay ?? 'No data yet'}
              </p>
              {mostProductiveDay && (
                <p className="text-xs text-accent">
                  {weeklyData.find(d => d.day === mostProductiveDay)?.completed ?? 0} tasks completed
                </p>
              )}
            </div>
            <div className="p-4 bg-card/50 rounded-lg border border-border">
              <p className="text-sm text-muted-foreground mb-1">Avg. Task Duration</p>
              <p className="text-lg font-semibold text-foreground">
                {avgFocusMinutes != null ? `${avgFocusMinutes} minutes` : 'No estimates yet'}
              </p>
              {avgFocusMinutes != null && (
                <p className="text-xs text-togi-violet">Based on {completedTasks.filter(t => (t.estimatedMinutes ?? 0) > 0).length} completed tasks</p>
              )}
            </div>
            <div className="p-4 bg-card/50 rounded-lg border border-border">
              <p className="text-sm text-muted-foreground mb-1">Task Creation Trend</p>
              <p className="text-lg font-semibold text-foreground">
                {backlogTrend == null ? 'No data yet' : backlogTrend > 0 ? `+${backlogTrend}%` : backlogTrend < 0 ? `${backlogTrend}%` : 'Steady'}
              </p>
              {backlogTrend != null && (
                <p className={`text-xs ${backlogTrend <= 0 ? 'text-accent' : 'text-destructive'}`}>
                  {backlogTrend <= 0 ? 'vs last week' : 'more tasks added vs last week'}
                </p>
              )}
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

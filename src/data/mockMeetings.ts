export interface CalendarMeeting {
  id: string;
  title: string;
  startHour: number;
  durationHours: number;
  color: string;
  type: 'video' | 'in-person' | 'phone';
  attendees?: string[];
  location?: string;
  day: number; // 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri
}


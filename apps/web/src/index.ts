export type TimelineEvent = {
  readonly stream: string;
  readonly kind: string;
  readonly timestamp: string;
};

export function newestEvent(events: readonly TimelineEvent[]): TimelineEvent | null {
  if (events.length === 0) {
    return null;
  }

  return [...events].sort((left, right) => {
    return Date.parse(right.timestamp) - Date.parse(left.timestamp);
  })[0];
}

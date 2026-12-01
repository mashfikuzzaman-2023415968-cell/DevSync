/**
 * Time left until a server deadline (D186, D199): the server's clock is the truth. The offset
 * between the server's `server_time` and this device is taken once, with the monotonic clock
 * (`performance.now`) measuring the time since, so changing the device clock doesn't move the
 * countdown. It ticks every minute (every second in the last minute), calls `onExpire` once at
 * zero (the caller refetches), and is marked `data-volatile` for screenshots (D197).
 */
import { Clock } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/cn";

const MINUTE_MS = 60_000;
const SECOND_MS = 1000;

/** "6 days 23 h", "5 h 12 min", "12 min", "45 s", or "now". */
export function timeLeftWords(ms: number): string {
  if (ms <= 0) return "now";
  const s = Math.ceil(ms / 1000);
  const days = Math.floor(s / 86_400);
  const hours = Math.floor((s % 86_400) / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  if (days > 0) return `${String(days)} ${days === 1 ? "day" : "days"} ${String(hours)} h`;
  if (hours > 0) return `${String(hours)} h ${String(minutes)} min`;
  if (minutes > 0) return `${String(minutes)} min`;
  return `${String(s)} s`;
}

/** A clock that reads the server's time: `serverTime` at the moment `startedAt` (monotonic). */
export function serverNow(serverTime: string, startedAt: number, monotonicNow: number): number {
  return new Date(serverTime).getTime() + (monotonicNow - startedAt);
}

export function Countdown({
  deadline,
  serverTime,
  prefix = "Approves automatically in",
  onExpire,
  className,
}: {
  deadline: string;
  serverTime: string;
  prefix?: string;
  onExpire?: () => void;
  className?: string;
}) {
  const startedAt = useRef(performance.now());
  const fired = useRef(false);
  const left = () =>
    new Date(deadline).getTime() - serverNow(serverTime, startedAt.current, performance.now());
  const [ms, setMs] = useState(left);

  useEffect(() => {
    startedAt.current = performance.now();
    fired.current = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      const value = left();
      setMs(value);
      if (value <= 0) {
        if (!fired.current) {
          fired.current = true;
          onExpire?.();
        }
        return;
      }
      timer = setTimeout(tick, value <= MINUTE_MS ? SECOND_MS : MINUTE_MS);
    };
    tick();
    return () => {
      clearTimeout(timer);
    };
    // `left` reads refs and these two props only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deadline, serverTime]);

  const soon = ms <= 2 * 86_400_000;
  return (
    <span
      data-volatile
      className={cn(
        "inline-flex items-center gap-1.5 text-body-sm",
        soon ? "font-medium text-warning" : "text-text-muted",
        className,
      )}
      title={new Date(deadline).toLocaleString("en-GB", { timeZone: "Asia/Dhaka" })}
    >
      <Clock className="size-4" aria-hidden="true" />
      {ms > 0 ? `${prefix} ${timeLeftWords(ms)}` : "Due now"}
    </span>
  );
}

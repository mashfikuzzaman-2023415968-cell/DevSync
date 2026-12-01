/**
 * Display formats (spec §13.1, §13.8 #4): money as ৳12,500 with Bangladeshi grouping,
 * dates as "12 Oct 2026" in Asia/Dhaka, relative times with the full date available,
 * percentages with at most one decimal, large counts abbreviated (12.4k), 0–1 scores
 * shown as whole numbers 0–100.
 */
const TZ = "Asia/Dhaka";

const grouped = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const dateFmt = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: TZ,
});
const dateTimeFmt = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: TZ,
});
const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

const MINUS = "−";

/** Bangladeshi grouping: the last 3 digits, then pairs ("1,20,00,000"). */
function groupDigits(digits: string): string {
  if (digits.length <= 3) return digits;
  const tail = digits.slice(-3);
  let head = digits.slice(0, -3);
  const pairs: string[] = [];
  while (head.length > 2) {
    pairs.unshift(head.slice(-2));
    head = head.slice(0, -2);
  }
  if (head) pairs.unshift(head);
  return [...pairs, tail].join(",");
}

/**
 * Paisa (integer) → "৳12,500", or "৳758.54" when paisa are present; negatives with "−".
 * The one money format of every layer (D199): integer arithmetic only (never a division of
 * paisa), the same rule and test vectors as the backend's `format_taka`.
 */
export function formatMoney(paisa: number): string {
  const whole = Math.trunc(paisa);
  const abs = Math.abs(whole);
  const cents = abs % 100;
  const taka = (abs - cents) / 100;
  const fraction = cents ? `.${String(cents).padStart(2, "0")}` : "";
  return `${whole < 0 ? MINUS : ""}৳${groupDigits(String(taka))}${fraction}`;
}

export function formatCount(n: number): string {
  const abs = Math.abs(n);
  if (abs < 1000) return grouped.format(n);
  const units: [number, string][] = [
    [1e9, "B"],
    [1e6, "M"],
    [1e3, "k"],
  ];
  for (const [size, unit] of units) {
    if (abs >= size) {
      const v = n / size;
      return `${v.toFixed(Math.abs(v) >= 100 ? 0 : 1).replace(/\.0$/, "")}${unit}`;
    }
  }
  return grouped.format(n);
}

export function formatPercent(fraction: number): string {
  return `${(fraction * 100).toFixed(1).replace(/\.0$/, "")}%`;
}

/** Reputation and test scores are stored 0–1 and shown 0–100 (spec §13.8 #4). */
export function formatScore(fraction: number): string {
  return String(Math.round(Math.min(1, Math.max(0, fraction)) * 100));
}

export function formatDate(value: Date | string): string {
  return dateFmt.format(new Date(value));
}

export function formatDateTime(value: Date | string): string {
  return dateTimeFmt.format(new Date(value));
}

export function formatDays(days: number): string {
  return `${String(days)} ${Math.abs(days) === 1 ? "day" : "days"}`;
}

const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 365 * 24 * 3600],
  ["month", 30 * 24 * 3600],
  ["week", 7 * 24 * 3600],
  ["day", 24 * 3600],
  ["hour", 3600],
  ["minute", 60],
];

/** "2 days ago" / "in 3 hours"; the caller shows formatDateTime in a tooltip. */
export function formatRelative(value: Date | string, now: Date = new Date()): string {
  const seconds = (new Date(value).getTime() - now.getTime()) / 1000;
  for (const [unit, size] of STEPS) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return "just now";
}

const KB = 1024;
const sizeFmt = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

/** File sizes: "820 bytes", "200 KB", "1.5 MB" (binary units, at most one decimal). */
export function formatBytes(bytes: number): string {
  if (bytes < KB) return `${String(bytes)} ${bytes === 1 ? "byte" : "bytes"}`;
  if (bytes < KB * KB) return `${sizeFmt.format(bytes / KB)} KB`;
  return `${sizeFmt.format(bytes / (KB * KB))} MB`;
}

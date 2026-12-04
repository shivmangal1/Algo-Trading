// Number, money and time formatting. All times are India Standard Time.

const IST = "Asia/Kolkata";

export function money(value: unknown): string {
  return `₹${Number(value || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** Money with an explicit sign, so profit/loss never relies on colour alone. */
export function signedMoney(value: unknown): string {
  const number = Number(value || 0);
  const sign = number > 0 ? "+" : number < 0 ? "−" : "";
  return `${sign}${money(Math.abs(number))}`;
}

export function marketNumber(value: unknown): string {
  return value == null || value === "" ? "--" : Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function strikeLabel(value: unknown): string {
  const number = Number(value);
  return Number.isFinite(number) ? number.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "--";
}

export type Tone = "positive" | "negative" | "neutral";
export function pnlTone(value: unknown): Tone {
  const number = Number(value);
  return number > 0 ? "positive" : number < 0 ? "negative" : "neutral";
}

export function tickTime(value: unknown): string {
  if (!value) return "No ticks yet";
  const date = new Date(String(value));
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleTimeString("en-IN", { timeZone: IST, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** Today's date in IST as YYYY-MM-DD. */
export function exchangeDay(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: IST, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

function istParts(now: Date) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-GB", { timeZone: IST, weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(now).map(part => [part.type, part.value]),
  );
  return { weekday: parts.weekday, minutes: Number(parts.hour) * 60 + Number(parts.minute) };
}

/** Regular NSE/BSE session on weekdays (exchange holidays are not known here). */
export function marketSession(now: Date = new Date()): { open: boolean; label: string } {
  const { weekday, minutes } = istParts(now);
  if (weekday === "Sat" || weekday === "Sun") return { open: false, label: "Weekend" };
  if (minutes >= 9 * 60 && minutes < 9 * 60 + 15) return { open: false, label: "Pre-open" };
  if (minutes >= 9 * 60 + 15 && minutes < 15 * 60 + 30) return { open: true, label: "Market open" };
  return { open: false, label: "Market closed" };
}

export function clockText(now: Date = new Date()): string {
  return now.toLocaleString("en-IN", { timeZone: IST, weekday: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function timeframeLabel(value: unknown): string {
  return Number(value) === 1440 ? "Day" : `${value}m`;
}

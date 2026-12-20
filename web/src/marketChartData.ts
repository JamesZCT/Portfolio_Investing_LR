import type { OhlcPoint } from "./api";

export type ChartPoint = OhlcPoint & {
  sma20: number | null;
  sma50: number | null;
  sma200: number | null;
  upper: number | null;
  lower: number | null;
  rsi: number | null;
  macd: number | null;
  signal: number | null;
};

const DAY_MS = 86_400_000;

function fridayOfWeek(date: string) {
  const day = new Date(`${date}T00:00:00Z`);
  return day.getTime() + ((12 - day.getUTCDay()) % 7) * DAY_MS;
}

function ema(value: number, previous: number | null, alpha: number) {
  return previous == null ? value : previous + alpha * (value - previous);
}

export function buildChartPoints(rows: OhlcPoint[]): ChartPoint[] {
  const byDate = new Map(rows.filter((row) => [row.open, row.high, row.low, row.close].every(Number.isFinite))
    .map((row) => [row.date, row]));
  const sorted = [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
  const closes = sorted.map((row) => row.close);
  let gain: number | null = null;
  let loss: number | null = null;
  let week = Number.NEGATIVE_INFINITY;
  let weeks = 0;
  let fast: number | null = null;
  let slow: number | null = null;
  let priorSignal: number | null = null;

  return sorted.map((row, index) => {
    const average = (window: number) => index + 1 < window ? null :
      closes.slice(index + 1 - window, index + 1).reduce((sum, value) => sum + value, 0) / window;
    const sma20 = average(20);
    const deviation = sma20 == null ? null : Math.sqrt(closes.slice(index - 19, index + 1)
      .reduce((sum, value) => sum + (value - sma20) ** 2, 0) / 20);

    if (index > 0) {
      const change = row.close - closes[index - 1];
      gain = ema(Math.max(change, 0), gain, 1 / 14);
      loss = ema(Math.max(-change, 0), loss, 1 / 14);
    }
    const rsi = index < 14 || gain == null || loss == null ? null :
      loss === 0 ? (gain === 0 ? 50 : 100) : 100 - 100 / (1 + gain / loss);

    // Commit only the previous week's close. Within this week, each session sees
    // a provisional weekly MACD based on that session's close, with no future bars.
    const currentWeek = fridayOfWeek(row.date);
    if (currentWeek !== week) {
      if (index > 0) {
        fast = ema(closes[index - 1], fast, 2 / 13);
        slow = ema(closes[index - 1], slow, 2 / 27);
        priorSignal = ema(fast - slow, priorSignal, 2 / 10);
      }
      week = currentWeek;
      weeks += 1;
    }
    const macd = ema(row.close, fast, 2 / 13) - ema(row.close, slow, 2 / 27);

    return {
      ...row, sma20, sma50: average(50), sma200: average(200), rsi,
      upper: sma20 != null && deviation != null ? sma20 + 2 * deviation : null,
      lower: sma20 != null && deviation != null ? sma20 - 2 * deviation : null,
      macd: weeks >= 26 ? macd : null,
      signal: weeks >= 26 ? ema(macd, priorSignal, 2 / 10) : null
    };
  });
}

export type RuleState = "above" | "below" | "high" | "low" | "inside" | "unavailable";

export function compare(a: number | null, b: number | null): RuleState {
  if (a == null || b == null) return "unavailable";
  return a >= b ? "above" : "below";
}

export function inRange(value: number, low: number | null, high: number | null): RuleState {
  if (low == null || high == null) return "unavailable";
  if (value >= high) return "high";
  if (value <= low) return "low";
  return "inside";
}

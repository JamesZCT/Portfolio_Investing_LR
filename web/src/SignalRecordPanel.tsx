import { SignalScoresPayload, resolveSnapshotUrl } from "./api";

type Language = "en" | "zh";

const GROUPS: Record<string, { en: string; zh: string; rightEn?: string; rightZh?: string; side: number }> = {
  buy_candidate: { en: "Momentum research candidates", zh: "动量研究候选", rightEn: "beat SPY", rightZh: "跑赢 SPY", side: 1 },
  hold_watch: { en: "Hold / watch", zh: "持有 / 观察", side: 0 },
  sell_avoid: { en: "Sell / avoid review", zh: "卖出 / 回避审查", rightEn: "trailed SPY", rightZh: "跑输 SPY", side: -1 }
};

export function SignalRecordPanel({ payload, language }: { payload: SignalScoresPayload; language: Language }) {
  const tr = (en: string, zh: string) => (language === "zh" ? zh : en);
  const sessions = payload.groups[0]?.horizons.map((horizon) => horizon.sessions) ?? [];
  const longest = payload.groups[0]?.horizons.at(-1);
  const missing = payload.groups.reduce((sum, group) => sum + (group.horizons.at(-1)?.missing ?? 0), 0);

  return (
    <div className="signal-record">
      <p>
        {tr(
          "After each close, the first 12 names of every list are written down. Returns start at the next open, before costs, and are shown as the difference from SPY. Green means the list was right, red means it was wrong.",
          "每个交易日收盘后，记录每个列表的前 12 只股票。收益从下一个交易日开盘价起算，未计交易成本，表中为与 SPY 的差值。绿色表示该列表判断正确，红色表示判断错误。"
        )}
      </p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{tr("List", "列表")}</th>
              {sessions.map((count) => (
                <th key={count}>{count === 1 ? tr("1 session vs SPY", "1 个交易日 vs SPY") : tr(`${count} sessions vs SPY`, `${count} 个交易日 vs SPY`)}</th>
              ))}
              <th>{tr("Replaced per day", "每日替换比例")}</th>
              <th>{tr("Max drawdown", "最大回撤")}</th>
            </tr>
          </thead>
          <tbody>
            {payload.groups.map(({ group, horizons, turnover, drawdown }) => {
              const label = GROUPS[group];
              return (
                <tr key={group}>
                  <td>{tr(label.en, label.zh)}</td>
                  {horizons.map((horizon) => (
                    <td key={horizon.sessions}>
                      <strong className={resultClass(horizon.average_excess, label.side)}>{signedPercent(horizon.average_excess)}</strong>
                      <small>
                        {horizon.hit_rate === null ? "" : `${wholePercent(horizon.hit_rate)} ${tr(label.rightEn ?? "", label.rightZh ?? "")}, `}
                        {horizon.signals} {tr("signals", "个信号")}
                      </small>
                    </td>
                  ))}
                  <td>{wholePercent(turnover)}</td>
                  <td>{signedPercent(drawdown)}</td>
                </tr>
              );
            })}
            <tr>
              <td>SPY</td>
              {sessions.map((count) => <td key={count} />)}
              <td />
              <td>{signedPercent(payload.benchmark_drawdown)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p>
        <strong>{tr("An early sign, not proof.", "这只是早期迹象，不能作为证明。")}</strong>{" "}
        {tr(
          `Recorded on ${payload.recorded_days} of ${payload.market_days} trading days since ${payload.first_date}. Neighbouring days repeat mostly the same market moves: only ${longest?.separate_periods ?? 0} periods of ${longest?.sessions} sessions do not overlap.`,
          `自 ${payload.first_date} 起，${payload.market_days} 个交易日中记录了 ${payload.recorded_days} 天。相邻日期的收益大部分重叠：互不重叠的 ${longest?.sessions} 日区间只有 ${longest?.separate_periods ?? 0} 个。`
        )}{" "}
        {missing > 0 ? tr(`${missing} signals have no later price, for example after a delisting.`, `${missing} 个信号没有后续价格，例如股票已退市。`) : ""}
      </p>
      <p>
        <a href={resolveSnapshotUrl("/data/us/signals.csv")} download>{tr("Every signal (CSV)", "全部信号 (CSV)")}</a>
        {" · "}
        <a href={resolveSnapshotUrl("/data/us/signal_days.csv")} download>{tr("Every day (CSV)", "每日记录 (CSV)")}</a>
      </p>
    </div>
  );
}

function resultClass(excess: number | null, side: number) {
  if (excess === null || side === 0) return "";
  return excess * side > 0 ? "positive" : "negative";
}

function signedPercent(value: number | null) {
  return value === null ? "–" : `${value > 0 ? "+" : ""}${(value * 100).toFixed(2)}%`;
}

function wholePercent(value: number | null) {
  return value === null ? "–" : `${Math.round(value * 100)}%`;
}

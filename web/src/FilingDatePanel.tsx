import { HistoricalValidationPayload } from "./api";

type Experiment = NonNullable<HistoricalValidationPayload["point_in_time_experiment"]>;
type Language = "en" | "zh";

const VERSIONS = [
  { track: "historical_membership_rule", evidence: null, en: "Price ranking only", zh: "只用价格排名" },
  { track: "filed_fundamentals_rule", evidence: "filed", en: "Weak filings skipped, read from the day after filing", zh: "跳过财报弱的公司，提交后第二天起才读" },
  { track: "early_fundamentals_rule", evidence: "early", en: "Weak filings skipped, read too early on purpose", zh: "跳过财报弱的公司，故意提前读" }
] as const;

export function FilingDatePanel({ experiment, language }: { experiment: Experiment; language: Language }) {
  const tr = (en: string, zh: string) => (language === "zh" ? zh : en);
  const filing = experiment.filing_experiment;
  if (!filing) return null;
  if (filing.status !== "available" || !filing.evidence || !filing.effect) {
    return <p className="filing-dates">{tr("SEC filings were not available for this run, so only prices were tested.", "本次运行没有拿到 SEC 财报，因此只测试了价格规则。")}</p>;
  }
  const { filed, early } = filing.evidence;
  const [passed, failed, unjudged] = [filed.candidates.passed, filed.candidates.failed, filed.candidates.not_judged].map(
    (count) => count.toLocaleString("en-US")
  );
  const flattered = filing.effect.early_minus_filed_cagr;

  return (
    <div className="filing-dates">
      <h4>{tr("Do company filings help, and what if they are read too early?", "财报有没有帮助？如果提前读到财报呢？")}</h4>
      <p>
        {tr(
          "All three versions walk down the same price ranking. Two of them skip companies whose SEC filings miss the live page's minimum scores for quality, balance sheet and growth.",
          "三个版本使用同一价格排名。其中两个会跳过 SEC 财报在质量、资产负债或增长上未达页面最低分的公司。"
        )}
      </p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{tr("Version", "版本")}</th>
              <th>{tr("CAGR", "年化收益")}</th>
              <th>Sharpe</th>
              <th>{tr("Max drawdown", "最大回撤")}</th>
              <th>{tr("Passed, next month", "通过的股票，下一个月")}</th>
              <th>{tr("Failed, next month", "未通过的股票，下一个月")}</th>
              <th>{tr("Gap", "差值")}</th>
            </tr>
          </thead>
          <tbody>
            {VERSIONS.map((version) => {
              const metrics = experiment.tracks?.find((track) => track.id === version.track)?.metrics;
              const evidence = version.evidence ? filing.evidence?.[version.evidence] : null;
              if (!metrics) return null;
              return (
                <tr key={version.track}>
                  <td>{tr(version.en, version.zh)}</td>
                  <td><strong>{signedPercent(metrics.cagr, 1)}</strong></td>
                  <td>{metrics.sharpe.toFixed(2)}</td>
                  <td>{signedPercent(metrics.max_drawdown, 1)}</td>
                  <td>{evidence ? signedPercent(evidence.passed_mean_return, 2) : ""}</td>
                  <td>{evidence ? signedPercent(evidence.failed_mean_return, 2) : ""}</td>
                  <td>
                    {evidence ? <strong>{signedPercent(evidence.mean_gap, 2)}</strong> : null}
                    {evidence?.t_statistic != null ? <small>t = {evidence.t_statistic.toFixed(1)}</small> : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p>
        <strong>{verdict(filed.t_statistic, tr)}</strong>
        {tr(" ", "")}
        {flattered > 0
          ? tr(
              `Reading filings too early adds ${points(flattered)} points a year that nobody could have earned.`,
              `提前读财报会让年化收益虚增 ${points(flattered)} 个百分点，实际上没有人能赚到。`
            )
          : tr("In this window, reading them too early did not flatter the return.", "在这段时间里，提前读财报没有美化收益。")}
      </p>
      <p>
        {tr(
          `The next-month columns compare every stock the price ranking liked, over ${filed.months} months. A t value below 2 can easily be chance. ${passed} candidates passed, ${failed} failed, and ${unjudged} could not be judged and stayed in: banks, insurers, REITs and companies whose filings are old or could not be found.`,
          `“下一个月”两列比较价格排名看好的全部股票，共 ${filed.months} 个月。t 值低于 2 时，很可能只是巧合。候选中 ${passed} 次通过，${failed} 次未通过，${unjudged} 次无法判断并保留：银行、保险、REIT，以及财报过旧或查不到的公司。`
        )}
        {early.months !== filed.months ? tr(` The early version has ${early.months} months.`, `提前读的版本为 ${early.months} 个月。`) : ""}
      </p>
    </div>
  );
}

function verdict(t: number | null, tr: (en: string, zh: string) => string) {
  if (t === null || Math.abs(t) < 2) return tr("The filing check does not pick winners here.", "在这里，财报检查挑不出赢家。");
  return t > 0
    ? tr("Stocks that passed the filing check did better.", "通过财报检查的股票表现更好。")
    : tr("Stocks that passed the filing check did worse.", "通过财报检查的股票表现更差。");
}

function signedPercent(value: number | null, digits: number) {
  return value === null ? "–" : `${value > 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`;
}

function points(value: number) {
  return (value * 100).toFixed(1);
}

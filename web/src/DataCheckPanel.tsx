import { HistoricalValidationPayload } from "./api";

type Experiment = NonNullable<HistoricalValidationPayload["point_in_time_experiment"]>;

const FUND_FEE = 0.002;

export function DataCheckPanel({ experiment, language }: { experiment: Experiment; language: "en" | "zh" }) {
  const tr = (en: string, zh: string) => (language === "zh" ? zh : en);
  const luck = experiment.start_day_check;
  const check = experiment.equal_weight_check;
  const spy = experiment.tracks?.find((track) => track.id === "point_in_time_benchmark")?.metrics.cagr;
  if (!luck && !check) return null;
  const complete = check?.fund_cagr != null && Math.abs(check.members_cagr - FUND_FEE - check.fund_cagr) < 0.004;

  return (
    <div className="filing-dates">
      <h4>{tr("How much of this is luck, and is anything missing?", "多少是运气？数据有没有缺漏？")}</h4>
      {luck && spy !== undefined ? (
        <p>
          {tr(
            `The rule trades every ${luck.start_days} trading days but does not say on which day to begin. Begun on each of ${luck.start_days} days in a row, the historical members made ${percent(luck.historical.mean_cagr)} a year on average, from ${percent(luck.historical.lowest_cagr)} to ${percent(luck.historical.highest_cagr)}. Today's survivors made ${percent(luck.survivor.mean_cagr)} on average, and SPY made ${percent(spy)}. The curves above show the first start day only.`,
            `规则每 ${luck.start_days} 个交易日调仓一次，但没有规定从哪天开始。从连续 ${luck.start_days} 个交易日分别开始，历史成分平均年化 ${percent(luck.historical.mean_cagr)}，最低 ${percent(luck.historical.lowest_cagr)}，最高 ${percent(luck.historical.highest_cagr)}。今天的幸存名单平均 ${percent(luck.survivor.mean_cagr)}，SPY 为 ${percent(spy)}。上面的曲线只是从第一天开始的那一次。`
          )}
        </p>
      ) : null}
      {check?.fund_cagr != null ? (
        <p>
          {tr(
            `All members held in equal parts made ${percent(check.members_cagr)} a year. ${check.fund}, the fund that does this with real money, made ${percent(check.fund_cagr)} after its fee of ${percent(FUND_FEE)}. `,
            `把全部成分股等额持有，年化 ${percent(check.members_cagr)}。真正用钱这样做的基金 ${check.fund}，扣除 ${percent(FUND_FEE)} 管理费后是 ${percent(check.fund_cagr)}。`
          )}
          <strong>
            {complete
              ? tr("The two agree, so hardly any company or price is missing.", "两者一致，说明公司和价格基本没有缺漏。")
              : tr("The gap is larger than the fee, so companies or prices are missing or wrong.", "差距超出管理费，说明有公司或价格缺漏或出错。")}
          </strong>
        </p>
      ) : null}
    </div>
  );
}

function percent(value: number) {
  return `${(value * 100).toFixed(1)}%`;
}

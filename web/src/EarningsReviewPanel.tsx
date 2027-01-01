import { EarningsReview, EarningsReviewsPayload } from "./api";

type Language = "en" | "zh";
type Translate = (en: string, zh: string) => string;
type Figure = EarningsReview["figures"][number];

const FIGURES: Record<string, [string, string]> = {
  revenue: ["Revenue", "营收"],
  operating_margin: ["Operating margin", "营业利润率"],
  net_income: ["Net income", "净利润"],
  diluted_eps: ["Earnings per share", "每股收益"],
  net_interest_income: ["Net interest income", "净利息收入"],
  credit_provision: ["Set aside for bad loans", "坏账拨备"],
  operating_cash_flow: ["Operating cash flow", "经营现金流"],
  capital_spending: ["Capital spending", "资本开支"],
  free_cash_flow: ["Free cash flow", "自由现金流"],
  buybacks: ["Share buybacks", "股票回购"],
  dividends: ["Dividends paid", "已付股息"],
  stock_pay: ["Pay in shares", "股权薪酬"],
  diluted_shares: ["Diluted shares", "稀释后股数"],
  debt: ["Debt", "债务"],
  cash: ["Cash", "现金"],
  receivables: ["Owed by customers", "应收账款"],
  inventory: ["Inventory", "库存"]
};

const SPECIALIST_CHECKS: Record<string, [string, string]> = {
  capital_ratio: ["Capital ratio (CET1)", "资本充足率（CET1）"],
  interest_margin: ["Net interest income or margin", "净利息收入或息差"],
  credit_quality: ["Credit quality", "信贷质量"],
  claims_ratio: ["Claims ratio", "赔付率"],
  reserves: ["Reserves", "准备金"],
  funds_from_operations: ["FFO or AFFO", "FFO 或 AFFO"],
  occupancy: ["Occupancy", "出租率"],
  debt_maturities: ["Debt maturities", "债务到期"],
  recurring_revenue: ["Recurring revenue (ARR, RPO)", "经常性收入（ARR、RPO）"]
};

const STATEMENTS: Record<string, [string, string]> = {
  guidance: ["Guidance", "业绩指引"],
  capital: ["Use of capital", "资金用途"]
};

const NOT_SAID: Record<string, [string, string]> = {
  guidance: ["None found in the release. Some companies give it only on the call.", "新闻稿里没有找到。有些公司只在电话会议上给出。"],
  capital: ["Nothing found in the release about dividends, buybacks or deals.", "新闻稿里没有找到分红、回购或收购的内容。"]
};

const READING: Record<string, [string, string]> = {
  ...STATEMENTS,
  main_risk: ["Main risk", "主要风险"],
  what_changed: ["What changed", "有什么变化"]
};

const RISK_SECTION: Record<string, [string, string]> = {
  new_risks: ["Headings that the annual report before it did not have. An old risk in new words can be among them.", "之前的年报没有的标题，其中可能有换了说法的旧风险。"],
  no_new_risks: ["The report repeats the risks of the last annual report. No new one was found.", "报告重复了上一份年报的风险，没有发现新的。"],
  unchanged: ["The company says that its risks have not changed since the last annual report.", "公司称，自上一份年报以来风险没有变化。"],
  names_none: ["The section names no risk itself. It points to another place, usually the last annual report.", "这一部分没有列出风险，只是指向别处，通常是上一份年报。"],
  no_section: ["The report has no section “Item 1A. Risk Factors”.", "报告没有“Item 1A. Risk Factors”这一部分。"],
  not_compared: ["The risks could not be compared with the last annual report.", "无法与上一份年报的风险对比。"]
};

export function EarningsReviewPanel({ payload, language }: { payload: EarningsReviewsPayload; language: Language }) {
  const tr: Translate = (en, zh) => (language === "zh" ? zh : en);
  return (
    <div className="earnings-reviews">
      <p>
        {tr(
          "The newest report of each company in the portfolio, newest first. Rules take the figures and the quotes from its SEC filings. They change no score, signal or position size.",
          "组合中每家公司的最新财报，最近的在前。数字和原话由规则从 SEC 文件中提取，不会改变任何评分、信号或仓位。"
        )}
      </p>
      {payload.companies.map((review) => (
        <Company key={review.ticker} review={review} language={language} tr={tr} />
      ))}
      {payload.problems.length ? (
        <p>
          {tr("Could not be read in the last run, so an older review stays:", "上次运行未能读取，因此保留旧的解读：")}{" "}
          {payload.problems.map(({ ticker }) => ticker).join(", ")}
        </p>
      ) : null}
    </div>
  );
}

function Company({ review, language, tr }: { review: EarningsReview; language: Language; tr: Translate }) {
  const { report, release, warnings } = review;
  const day = (value: string) => formatDay(value, language);
  const period = report.form === "10-K" ? tr("Year", "财年") : tr("Quarter", "季度");

  return (
    <article className="earnings-review">
      <header>
        <strong>{review.ticker}</strong>
        <small>
          {tr(`${period} to ${day(report.period_end)}`, `${period}截至 ${day(report.period_end)}`)}
          <br />
          {tr(`Filed ${day(report.filed)}`, `提交于 ${day(report.filed)}`)}
        </small>
      </header>
      <div>
        <p className="earnings-takeaway">{review.takeaway[language]}</p>
        <p className={warnings.length ? "earnings-risk raised" : "earnings-risk"}>
          {review.risk[language]}
          {warnings.length > 1 ? <small> {tr(`and ${warnings.length - 1} more`, `另有 ${warnings.length - 1} 项`)}</small> : null}
        </p>
        {review.release_is_newer && release ? (
          <p>
            {tr(
              `Newer results came out on ${day(release.filed)}. The quotes are from them, the figures still from the report above.`,
              `${day(release.filed)} 已公布更新的业绩。原话来自新业绩，数字仍来自上面的报告。`
            )}
          </p>
        ) : null}
        <details>
          <summary>{tr("Figures, quotes and sources", "数字、原话与来源")}</summary>
          <div className="earnings-detail">
            <FigureTable review={review} language={language} tr={tr} />
            {warnings.length > 1 ? (
              <>
                <h4>{tr(`Warnings: ${warnings.length} of ${review.checks_run} checks`, `预警：${review.checks_run} 项检查中有 ${warnings.length} 项`)}</h4>
                <ul>
                  {warnings.map((warning) => <li key={warning.id}>{warning.text[language]}</li>)}
                </ul>
              </>
            ) : null}
            <Quotes review={review} tr={tr} />
            <h4>{tr("Risk section", "风险部分")}</h4>
            <p>
              {named(RISK_SECTION, review.risk_factors.status, tr)}{" "}
              <Source href={report.url}>{report.form}</Source>
            </p>
            {review.risk_factors.new.length ? (
              <ul>
                {review.risk_factors.new.map((risk) => <li key={risk}>“{risk}”</li>)}
              </ul>
            ) : null}
            <Reading reading={review.reading} language={language} tr={tr} />
          </div>
        </details>
      </div>
    </article>
  );
}

function FigureTable({ review, language, tr }: { review: EarningsReview; language: Language; tr: Translate }) {
  if (!review.figures.length) return null;
  const { report } = review;
  return (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{tr("Figure", "指标")}</th>
              <th>{tr("Period", "期间")}</th>
              <th>{tr("Now", "本期")}</th>
              <th>{tr("Before", "之前")}</th>
              <th>{tr("Change", "变化")}</th>
              <th>{tr("Evidence", "依据")}</th>
            </tr>
          </thead>
          <tbody>
            {review.figures.map((figure) => (
              <tr key={figure.id}>
                <td>{named(FIGURES, figure.id, tr)}</td>
                <td>{periodName(figure.weeks, tr)}</td>
                <td><strong>{amount(figure.value, figure.unit)}</strong></td>
                <td>
                  {figure.before === null ? "–" : amount(figure.before, figure.unit)}
                  {figure.before !== null && !figure.weeks && figure.before_end ? (
                    <small>{formatDay(figure.before_end, language)}</small>
                  ) : null}
                </td>
                <td>{changeText(figure, tr)}</td>
                <td>{figure.kind === "reported" ? tr("Reported", "公司申报") : tr("Calculated", "计算得出")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        {tr(`All from the ${report.form} filed ${formatDay(report.filed, language)}:`, `全部来自 ${formatDay(report.filed, language)} 提交的 ${report.form}：`)}{" "}
        <Source href={report.url}>{tr("open at the SEC", "在 SEC 打开")}</Source>
      </p>
    </>
  );
}

function Quotes({ review, tr }: { review: EarningsReview; tr: Translate }) {
  const { release, statements, specialist_checks: checks } = review;
  if (!release) return <p>{tr("No earnings release was found.", "没有找到业绩新闻稿。")}</p>;
  return (
    <>
      <h4>
        {tr("In the company's words", "公司原话")} <Source href={release.url}>{tr("earnings release", "业绩新闻稿")}</Source>
      </h4>
      <dl>
        {(["guidance", "capital"] as const).map((topic) => {
          const said = statements.filter((statement) => statement.topic === topic);
          return (
            <div key={topic}>
              <dt>{named(STATEMENTS, topic, tr)}</dt>
              {said.map(({ text, context }) => (
                <dd key={text}>
                  {context ? <small>{context}</small> : null}“{text}”
                </dd>
              ))}
              {said.length ? null : <dd>{named(NOT_SAID, topic, tr)}</dd>}
            </div>
          );
        })}
        {checks.map(({ id, text }) => (
          <div key={id}>
            <dt>{named(SPECIALIST_CHECKS, id, tr)}</dt>
            <dd>{text ? `“${text}”` : tr("Not found in the release. Look it up in the report before you rely on this review.", "新闻稿里没有找到。依赖这份解读之前，请先到报告里查。")}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

function Reading({ reading, language, tr }: { reading: EarningsReview["reading"]; language: Language; tr: Translate }) {
  return (
    <div className="earnings-reading">
      <h4>{tr("AI reading", "AI 解读")}</h4>
      {reading?.sentences.length ? (
        <>
          <p>
            {tr(
              `Inference by ${reading.model}, not a reported fact. Every number in it was found in the evidence named below it, but the wording can still be wrong.`,
              `由 ${reading.model} 推断，不是公司申报的事实。其中每个数字都能在下方依据中找到，但表述仍可能有误。`
            )}
          </p>
          <dl>
            {reading.sentences.map((sentence) => (
              <div key={sentence.topic}>
                <dt>{named(READING, sentence.topic, tr)}</dt>
                <dd>
                  {sentence[language]}
                  <small>{tr("Based on", "依据")}: {sentence.based_on.join(" · ")}</small>
                </dd>
              </div>
            ))}
          </dl>
        </>
      ) : (
        <p>{tr("None yet. It is added when the PC with the local model is on. Everything above works without it.", "暂无。装有本地模型的电脑开机后才会加上。以上内容不依赖它。")}</p>
      )}
    </div>
  );
}

function Source({ href, children }: { href: string; children: React.ReactNode }) {
  return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
}

function named(names: Record<string, [string, string]>, id: string, tr: Translate) {
  const [en, zh] = names[id] ?? [id, id];
  return tr(en, zh);
}

function periodName(weeks: number, tr: Translate) {
  if (!weeks) return tr("Last day", "期末");
  if (weeks === 13 || weeks === 14) return tr("Quarter", "季度");
  if (weeks === 26 || weeks === 27) return tr("6 months", "6 个月");
  if (weeks === 39 || weeks === 40) return tr("9 months", "9 个月");
  if (weeks === 52 || weeks === 53) return tr("Year", "全年");
  return tr(`${weeks} weeks`, `${weeks} 周`);
}

function amount(value: number, unit: Figure["unit"]) {
  if (unit === "percent") return `${value.toFixed(1)}%`;
  if (unit === "usd_per_share") return `${value < 0 ? "-" : ""}$${Math.abs(value).toFixed(2)}`;
  const [size, letter] = Math.abs(value) >= 1e9 ? [1e9, "B"] : Math.abs(value) >= 1e6 ? [1e6, "M"] : [1, ""];
  const short = (Math.abs(value) / size).toLocaleString("en-US", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
  return `${value < 0 ? "-" : ""}${unit === "usd" ? "$" : ""}${short}${letter}`;
}

function changeText({ change, unit }: Figure, tr: Translate) {
  if (change === null) return "–";
  const tenths = Math.round(change * 10) / 10 || 0;
  const signed = `${tenths > 0 ? "+" : ""}${tenths.toFixed(1)}`;
  return unit === "percent" ? `${signed} ${tr("points", "个百分点")}` : `${signed}%`;
}

function formatDay(value: string, language: Language) {
  return new Date(`${value}T00:00:00Z`).toLocaleDateString(language === "zh" ? "zh-CN" : "en-US", {
    timeZone: "UTC",
    year: "numeric",
    month: "short",
    day: "numeric"
  });
}

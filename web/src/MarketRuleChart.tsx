import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";

import type { MarketTimingPayload, OhlcPoint } from "./api";
import { actionLabel, localizeHeadline } from "./MarketTimingPanel";
import { buildChartPoints, compare, inRange, type ChartPoint, type RuleState } from "./marketChartData";

type Language = "en" | "zh";
type Copy = [string, string];
type Rule = { label: Copy; status: (point: ChartPoint) => RuleState; value: (point: ChartPoint) => string };

const OVERLAYS = [
  { id: "sma20", label: "MA 20", color: "#78baff" },
  { id: "sma50", label: "MA 50", color: "#f3c173" },
  { id: "sma200", label: "MA 200", color: "#c2a7ff" },
  { id: "bands", label: "BB (20, 2σ)", color: "#738daf" }
] as const;

const STATES: Record<RuleState, Copy> = {
  above: ["At or above", "达到或高于"],
  below: ["Below", "低于"],
  high: ["Upper level", "触及上限"],
  low: ["Lower level", "触及下限"],
  inside: ["In range", "区间内"],
  unavailable: ["Insufficient history", "历史数据不足"]
};

const stateColor: Record<RuleState, string> = {
  above: "#55d6ab", below: "#ff8f98", high: "#f3c173", low: "#9ecaff",
  inside: "#8295ae", unavailable: "transparent"
};

const number = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fmt = (value: number | null) => value == null ? "—" : number.format(value);
const pair = (a: number | null, b: number | null) => fmt(a) + " / " + fmt(b);

const RULES: Rule[] = [
  { label: ["20-day vs 50-day MA", "20 日均线 vs 50 日均线"], status: (p) => compare(p.sma20, p.sma50), value: (p) => pair(p.sma20, p.sma50) },
  { label: ["50-day vs 200-day MA", "50 日均线 vs 200 日均线"], status: (p) => compare(p.sma50, p.sma200), value: (p) => pair(p.sma50, p.sma200) },
  { label: ["Close vs 50-day MA", "收盘 vs 50 日均线"], status: (p) => compare(p.close, p.sma50), value: (p) => pair(p.close, p.sma50) },
  { label: ["Close vs 200-day MA", "收盘 vs 200 日均线"], status: (p) => compare(p.close, p.sma200), value: (p) => pair(p.close, p.sma200) },
  { label: ["Close vs Bollinger Bands", "收盘 vs 布林带"], status: (p) => inRange(p.close, p.lower, p.upper), value: (p) => pair(p.lower, p.upper) },
  { label: ["RSI(14) vs 30 / 70", "RSI(14) vs 30 / 70"], status: (p) => p.rsi == null ? "unavailable" : inRange(p.rsi, 30, 70), value: (p) => fmt(p.rsi) },
  { label: ["Weekly MACD vs signal", "周线 MACD vs 信号线"], status: (p) => compare(p.macd, p.signal), value: (p) => pair(p.macd, p.signal) }
];

const RANGES: { sessions: number; label: Copy }[] = [
  { sessions: 63, label: ["3M", "3 个月"] },
  { sessions: 126, label: ["6M", "6 个月"] },
  { sessions: 252, label: ["1Y", "1 年"] }
];

export function MarketRuleChart({ rows, ticker, mode, timing, language }: {
  rows: OhlcPoint[];
  ticker: string;
  mode: string;
  timing?: MarketTimingPayload;
  language: Language;
}) {
  const tr = (copy: Copy) => copy[language === "zh" ? 1 : 0];
  const points = useMemo(() => buildChartPoints(rows), [rows]);
  const [range, setRange] = useState(126);
  const [overlay, setOverlay] = useState({ sma20: true, sma50: true, sma200: true, bands: true });
  const [rule, setRule] = useState(0);
  const [pinnedDate, setPinnedDate] = useState<string | null>(null);
  const [hoverDate, setHoverDate] = useState<string | null>(null);
  const visible = points.slice(-range);
  if (visible.length < 2) return <p className="timing-empty">{tr(["No daily OHLC data available.", "暂无日线开高低收数据。"])}</p>;

  const latest = visible[visible.length - 1];
  const activeIndex = visible.findIndex((point) => point.date === (hoverDate ?? pinnedDate));
  const selected = activeIndex < 0 ? visible.length - 1 : activeIndex;
  const point = visible[selected];
  const timingRow = timing?.rows.find((row) => row.ticker === ticker);
  const activeRule = RULES[rule];
  const plotTitle = tr(["Daily candlesticks with technical rules", "日 K 线与技术规则"]);
  const instrument = ticker === "SPY" ? tr(["SPY · S&P 500 ETF", "SPY · 标普 500 ETF"]) : ticker;

  function choose(index: number) {
    setHoverDate(null);
    setPinnedDate(visible[index].date);
  }

  return (
    <div className="market-rule-workspace">
      <div className="market-rule-terminal">
        <div className="market-chart-toolbar">
          <div className="market-chart-heading">
            <strong>{instrument}</strong>
            <span>{tr(mode === "sandbox" ? ["Simulated daily OHLC", "模拟日线"] : ["Adjusted daily OHLC", "复权日线"])} · {tr(["Through", "截至"])} {latest.date}</span>
          </div>
          <div className="market-chart-segments" role="group" aria-label={tr(["Chart range", "图表区间"])}>
            {RANGES.map(({ sessions, label }) => (
              <button type="button" key={sessions} aria-pressed={range === sessions} onClick={() => {
                setRange(sessions);
                setHoverDate(null);
                if (!points.slice(-sessions).some((row) => row.date === pinnedDate)) setPinnedDate(null);
              }}>{tr(label)}</button>
            ))}
          </div>
        </div>

        <div className="market-chart-legend" role="group" aria-label={tr(["Price overlays", "主图叠加指标"])}>
          {OVERLAYS.map(({ id, label, color }) => (
            <button key={id} type="button" aria-pressed={overlay[id]} onClick={() => setOverlay({ ...overlay, [id]: !overlay[id] })}>
              <i style={{ background: color }} />{label}
            </button>
          ))}
        </div>

        <div className="market-chart-ohlc">
          <time dateTime={point.date}>{point.date}</time>
          <span>O {fmt(point.open)}</span><span>H {fmt(point.high)}</span><span>L {fmt(point.low)}</span><span>C {fmt(point.close)}</span>
        </div>

        <MarketPlot rows={visible} before={points[points.length - visible.length - 1]} selected={selected} overlay={overlay} rule={activeRule}
          bandLabel={tr(activeRule.label)} title={plotTitle} onHover={setHoverDate} onSelect={choose} />

        <div className="market-chart-footer">
          <span>{tr(["Tap or click a candle to pin the date.", "点击 K 线可固定日期。"])}</span>
          <div className="market-chart-segments">
            <button type="button" aria-label={tr(["Previous session", "上一交易日"])} disabled={selected === 0} onClick={() => choose(selected - 1)}><ChevronLeft size={16} /></button>
            <button type="button" aria-label={tr(["Next session", "下一交易日"])} disabled={selected === visible.length - 1} onClick={() => choose(selected + 1)}><ChevronRight size={16} /></button>
            <button type="button" className="market-chart-latest" onClick={() => { setPinnedDate(null); setHoverDate(null); }}>{tr(["Latest", "最新"])}</button>
          </div>
        </div>
      </div>

      <aside className="market-rule-aside" aria-label={tr(["Rule reactions", "规则反应"])}>
        <header>
          <h3>{tr(["Rule reactions", "规则反应"])}</h3>
          <span>{point.date}</span>
        </header>
        <p className="market-rule-instruction">{tr(["Select a rule to see its changes on the chart.", "点选规则，在图上查看它何时改变状态。"])}</p>
        <div className="market-rule-list">
          {RULES.map((item, index) => {
            const state = item.status(point);
            return (
              <button key={item.label[0]} type="button" aria-pressed={rule === index} onClick={() => setRule(index)}>
                <span><strong>{tr(item.label)}</strong><small>{item.value(point)}</small></span>
                <span className={"market-rule-status " + state}>{tr(STATES[state])}</span>
              </button>
            );
          })}
        </div>
        {timingRow ? (
          <div className="market-rule-posture">
            <span>{tr(["Published tactical posture", "已发布的战术判断"])} · {timingRow.as_of}</span>
            <strong>{actionLabel(timingRow.tactical_action, language)}</strong>
            <p>{localizeHeadline(timingRow.headline, language)}</p>
            <p>{tr(["Bearish confirmations", "看空确认"])} {timingRow.bearish_confirmation_count}/4 · {tr(["A break below the 200-day MA requires 3/4 confirmations to reduce exposure.", "跌破 200 日均线后，降仓还需要至少 3 项确认。"])}</p>
            <a href="#market-timing">{tr(["View strategy evidence", "查看策略依据"])} <span aria-hidden="true">↘</span></a>
          </div>
        ) : null}
      </aside>
    </div>
  );
}

type OverlayVisibility = Record<(typeof OVERLAYS)[number]["id"], boolean>;

function MarketPlot({ rows, before, selected, overlay, rule, bandLabel, title, onHover, onSelect }: {
  rows: ChartPoint[];
  before?: ChartPoint;
  selected: number;
  overlay: OverlayVisibility;
  rule: Rule;
  bandLabel: string;
  title: string;
  onHover: (date: string | null) => void;
  onSelect: (index: number) => void;
}) {
  const plot = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(740);
  useEffect(() => {
    const svg = plot.current;
    if (!svg) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width) setWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(svg);
    return () => observer.disconnect();
  }, []);

  const compact = width < 500;
  const left = 12;
  const right = width - (compact ? 53 : 66);
  const priceTop = 15;
  const priceBottom = compact ? 207 : 269;
  const stripTop = priceBottom + 20;
  const rsiTop = stripTop + 55;
  const macdTop = rsiTop + 70;
  const macdBottom = macdTop + 55;
  const chartHeight = macdBottom + 30;
  const step = (right - left) / rows.length;
  const x = (index: number) => left + (index + 0.5) * step;
  const head = rows[selected];
  const priceValues = rows.flatMap((p) => [
    p.low, p.high, overlay.sma20 ? p.sma20 : null, overlay.sma50 ? p.sma50 : null,
    overlay.sma200 ? p.sma200 : null, overlay.bands ? p.lower : null, overlay.bands ? p.upper : null
  ]).filter((value): value is number => value != null);
  const priceMin = Math.min(...priceValues);
  const priceMax = Math.max(...priceValues);
  const edge = Math.max(0.01, (priceMax - priceMin) * 0.05);
  const priceY = (value: number) => priceBottom - (value - priceMin + edge) / (priceMax - priceMin + 2 * edge) * (priceBottom - priceTop);
  const rsiY = (value: number) => rsiTop + 45 - value / 100 * 45;
  const macdMax = Math.max(0.01, ...rows.flatMap((p) => p.macd == null || p.signal == null ? [] : [
    Math.abs(p.macd), Math.abs(p.signal), Math.abs(p.macd - p.signal)
  ]));
  const macdY = (value: number) => macdTop + 27.5 - value / macdMax * 24;
  const candleWidth = Math.max(0.8, Math.min(9, step * 0.65));
  const ticks = Array.from({ length: 5 }, (_, index) => priceMin + (priceMax - priceMin) * index / 4)
    .filter((value, index, values) => index === 0 || fmt(value) !== fmt(values[index - 1]));
  const tickCount = compact ? 3 : 6;
  const dateTicks = [...new Set(Array.from({ length: tickCount }, (_, index) => Math.round(index * (rows.length - 1) / (tickCount - 1))))];
  const bandRows = rows.map((row, i) => ({ row, i })).filter(({ row }) => row.upper != null && row.lower != null);
  const bandArea = bandRows.map(({ row, i }) => x(i) + "," + priceY(row.upper!))
    .concat([...bandRows].reverse().map(({ row, i }) => x(i) + "," + priceY(row.lower!))).join(" ");
  const states = rows.map(rule.status);

  function series(key: keyof ChartPoint, y: (value: number) => number) {
    let started = false;
    return rows.map((row, index) => {
      const value = row[key];
      if (typeof value !== "number") {
        started = false;
        return "";
      }
      const coordinate = (started ? "L" : "M") + x(index) + " " + y(value);
      started = true;
      return coordinate;
    }).join(" ");
  }

  function pointerIndex(event: PointerEvent<SVGSVGElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const svgX = (event.clientX - rect.left) * width / rect.width;
    return Math.max(0, Math.min(rows.length - 1, Math.floor((svgX - left) / step)));
  }

  return (
    <svg ref={plot} role="img" aria-label={title} className="market-rule-svg" viewBox={"0 0 " + width + " " + chartHeight}
      style={{ height: chartHeight }}
      onPointerMove={(event) => { if (event.pointerType === "mouse") onHover(rows[pointerIndex(event)].date); }}
      onPointerLeave={() => onHover(null)}
      onPointerUp={(event) => { if (event.button === 0) onSelect(pointerIndex(event)); }}>
      {dateTicks.map((index) => <line key={index} x1={x(index)} x2={x(index)} y1={priceTop} y2={macdBottom} className="market-chart-grid" />)}
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={left} x2={right} y1={priceY(tick)} y2={priceY(tick)} className="market-chart-grid" />
          <text x={right + 7} y={priceY(tick)} dominantBaseline="middle">{fmt(tick)}</text>
        </g>
      ))}
      {overlay.bands && bandRows.length > 1 ? (
        <g className="market-chart-bands">
          <polygon points={bandArea} />
          <path d={series("upper", priceY)} /><path d={series("lower", priceY)} />
        </g>
      ) : null}
      {rows.map((p, index) => {
        const color = p.close >= p.open ? stateColor.above : stateColor.below;
        return (
          <g key={p.date} fill={color} stroke={color}>
            <line x1={x(index)} x2={x(index)} y1={priceY(p.high)} y2={priceY(p.low)} />
            <rect x={x(index) - candleWidth / 2} y={priceY(Math.max(p.open, p.close))} width={candleWidth}
              height={Math.max(1, Math.abs(priceY(p.open) - priceY(p.close)))} stroke="none" />
          </g>
        );
      })}
      {OVERLAYS.map(({ id, color }) => id !== "bands" && overlay[id] ?
        <path key={id} className="market-chart-indicator" stroke={color} d={series(id, priceY)} /> : null)}

      <text x={left} y={stripTop + 9} className="market-chart-plot-label">{bandLabel}</text>
      <rect x={left} y={stripTop + 16} width={right - left} height={7} rx={2} fill="#1c3048" />
      {states.map((state, index) => {
        const previous = index > 0 ? states[index - 1] : before && rule.status(before);
        return (
          <g key={rows[index].date} fill={stateColor[state]}>
            <rect x={left + step * index} y={stripTop + 16} width={step + 0.05} height={7} opacity={0.82} />
            {previous && previous !== "unavailable" && state !== "unavailable" && previous !== state ?
              <circle cx={x(index)} cy={priceBottom + 6} r={2.7} /> : null}
          </g>
        );
      })}

      <text x={left} y={rsiTop - 5} className="market-chart-plot-label">RSI (14)  {fmt(head.rsi)}</text>
      {[30, 70].map((value) => (
        <g key={value}>
          <line x1={left} x2={right} y1={rsiY(value)} y2={rsiY(value)} className="market-chart-grid threshold" />
          <text x={right + 7} y={rsiY(value)} dominantBaseline="middle">{value}</text>
        </g>
      ))}
      <path className="market-chart-indicator" stroke="#c2a7ff" d={series("rsi", rsiY)} />

      <text x={left} y={macdTop - 5} className="market-chart-plot-label">MACD (W 12, 26, 9)  {pair(head.macd, head.signal)}</text>
      <line x1={left} x2={right} y1={macdY(0)} y2={macdY(0)} className="market-chart-grid threshold" />
      <text x={right + 7} y={macdY(0)} dominantBaseline="middle">0</text>
      {rows.map((p, index) => {
        if (p.macd == null || p.signal == null) return null;
        const delta = p.macd - p.signal;
        return <rect key={p.date} x={x(index) - candleWidth / 2} y={Math.min(macdY(0), macdY(delta))}
          width={candleWidth} height={Math.abs(macdY(delta) - macdY(0))} fill={delta >= 0 ? stateColor.above : stateColor.below} opacity={0.57} />;
      })}
      <path className="market-chart-indicator" stroke="#78baff" d={series("macd", macdY)} />
      <path className="market-chart-indicator" stroke="#f3c173" d={series("signal", macdY)} />

      <line className="market-chart-cursor" x1={x(selected)} x2={x(selected)} y1={priceTop} y2={macdBottom} />
      <circle cx={x(selected)} cy={priceY(head.close)} r={3.4} fill="#f2f7fc" stroke="#111d30" />
      <rect x={right + 3} y={priceY(head.close) - 8} width={width - right - 4} height={16} rx={3} className="market-chart-axis-pill" />
      <text x={right + 7} y={priceY(head.close)} dominantBaseline="middle" className="market-chart-axis-value">{fmt(head.close)}</text>
      {dateTicks.map((index, position) => <text key={index}
        x={x(index)} y={macdBottom + 21} textAnchor={position === 0 ? "start" : position === dateTicks.length - 1 ? "end" : "middle"}>
        {compact ? rows[index].date.slice(5) : rows[index].date}
      </text>)}
    </svg>
  );
}

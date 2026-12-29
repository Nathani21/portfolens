import { z } from "zod";
import { Catalog } from "@a2ui/web_core";
import { CommonSchemas } from "@a2ui/web_core/v1_0";
import {
  A2uiCard,
  A2uiColumn,
  A2uiDivider,
  A2uiList,
  A2uiRow,
  A2uiText,
  BASIC_FUNCTIONS,
  BasicCatalogThemeSchema,
} from "@a2ui/web_core/catalogs/basic/v1";
import { createComponentImplementation } from "@a2ui/react";
import { cleanTicker, reportHref } from "./reports/reports";

// Must match PORTFOLENS_CATALOG_ID in backend/ui_builders.py.
export const PORTFOLENS_CATALOG_ID =
  "https://github.com/Nathani21/portfolens/catalogs/v1";

/** A number coloured by its trend: green for "up", red for "down", grey for "flat". */
export const ChangeApi = {
  name: "Change",
  schema: z.object({
    text: CommonSchemas.DynamicString,
    trend: CommonSchemas.DynamicString,
  }),
};

const TREND_CLASSES: Record<string, string> = {
  up: "text-emerald-400",
  down: "text-red-400",
  flat: "text-neutral-400",
};

export const Change = createComponentImplementation(ChangeApi, ({ props }) => (
  <span className={TREND_CLASSES[props.trend ?? "flat"] ?? TREND_CLASSES.flat}>
    {props.text}
  </span>
));

/** Parses "228.10,229.46" into numbers, dropping anything that isn't a number. */
function parsePoints(points: string | undefined): number[] {
  if (!points) return [];
  return points
    .split(",")
    .map((token) => token.trim())
    .filter((token) => token !== "")
    .map(Number)
    .filter((n) => Number.isFinite(n));
}

const SPARK_STROKES: Record<string, string> = {
  up: "stroke-emerald-400",
  down: "stroke-red-400",
  flat: "stroke-neutral-400",
};

/** A small price line. `points` is a comma-separated string of closes, oldest first. */
export const SparklineApi = {
  name: "Sparkline",
  schema: z.object({
    points: CommonSchemas.DynamicString,
    trend: CommonSchemas.DynamicString,
  }),
};

const SPARK_WIDTH = 120;
const SPARK_HEIGHT = 32;

/** The SVG line itself, shared by Sparkline and HoldingRow. */
function SparkLine({ points, trend }: { points?: string; trend?: string }) {
  const values = parsePoints(points);
  if (values.length < 2) {
    return <div className="h-8" aria-hidden="true" />;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const coords = values
    .map((value, i) => {
      const x = (i / (values.length - 1)) * SPARK_WIDTH;
      const y = SPARK_HEIGHT - ((value - min) / range) * SPARK_HEIGHT;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const stroke = SPARK_STROKES[trend ?? "flat"] ?? SPARK_STROKES.flat;
  return (
    <svg
      viewBox={`0 -2 ${SPARK_WIDTH} ${SPARK_HEIGHT + 4}`}
      preserveAspectRatio="none"
      className="h-8 w-full"
      role="img"
      aria-label={`Price trend over ${values.length} days: ${trend ?? "flat"}`}
    >
      <polyline
        points={coords}
        fill="none"
        className={stroke}
        strokeWidth={1.6}
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

export const Sparkline = createComponentImplementation(SparklineApi, ({ props }) => (
  <div className="px-4">
    <SparkLine points={props.points} trend={props.trend} />
  </div>
));

/** A thin bar showing a holding's share of the portfolio. `percent` is "0" to "100". */
export const AllocationBarApi = {
  name: "AllocationBar",
  schema: z.object({
    percent: CommonSchemas.DynamicString,
  }),
};

export const AllocationBar = createComponentImplementation(
  AllocationBarApi,
  ({ props }) => {
    const raw = Number(props.percent);
    const percent = Number.isFinite(raw) ? Math.min(Math.max(raw, 0), 100) : 0;
    return (
      <div
        className="mt-1 h-1.5 w-32 overflow-hidden rounded-full bg-neutral-800"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-label="Share of portfolio"
      >
        <div className="h-full rounded-full bg-sky-400" style={{ width: `${percent}%` }} />
      </div>
    );
  },
);

// --- Dashboard layout components (styled here, arranged by the backend) ---

const ARROWS: Record<string, string> = { up: "▲ ", down: "▼ " };

/** Demo/live label. `tone` is "demo" (amber) or "live" (green). */
export const BadgeApi = {
  name: "Badge",
  schema: z.object({
    text: CommonSchemas.DynamicString,
    tone: CommonSchemas.DynamicString,
  }),
};

export const Badge = createComponentImplementation(BadgeApi, ({ props }) => (
  <span
    className={`mb-4 inline-flex w-fit rounded-full border px-3 py-1 text-xs font-medium ${
      props.tone === "live"
        ? "border-emerald-800 bg-emerald-950 text-emerald-300"
        : "border-amber-800 bg-amber-950 text-amber-300"
    }`}
  >
    {props.text}
  </span>
));

/** A KPI card: label, big value, small detail. Value and detail take the trend's colour. */
export const StatCardApi = {
  name: "StatCard",
  schema: z.object({
    label: CommonSchemas.DynamicString,
    value: CommonSchemas.DynamicString,
    detail: CommonSchemas.DynamicString,
    trend: CommonSchemas.DynamicString,
  }),
};

export const StatCard = createComponentImplementation(StatCardApi, ({ props }) => {
  const trend = props.trend ?? "flat";
  const color = trend === "flat" ? "text-neutral-100" : TREND_CLASSES[trend] ?? "text-neutral-100";
  const detailColor = trend === "flat" ? "text-neutral-400" : color;
  return (
    <div className="h-full min-w-0 flex-1 basis-0 p-2">
      <div className="flex h-full flex-col gap-2 rounded-2xl border border-neutral-800 bg-neutral-900 px-5 py-4">
        <span className="text-sm font-medium text-neutral-400">{props.label}</span>
        <span className={`font-mono text-2xl font-medium tracking-tight sm:text-3xl ${color}`}>
          {props.value}
        </span>
        <span className={`text-sm ${detailColor}`}>
          {ARROWS[trend] ?? ""}
          {props.detail}
        </span>
      </div>
    </div>
  );
});

/** A section heading above a list of holdings. */
export const SectionTitleApi = {
  name: "SectionTitle",
  schema: z.object({ text: CommonSchemas.DynamicString }),
};

export const SectionTitle = createComponentImplementation(SectionTitleApi, ({ props }) => (
  <h2 className="mb-3 mt-8 px-2 text-lg font-semibold text-neutral-100">{props.text}</h2>
));

// Column widths shared by the header and every row. On narrow screens the
// sparkline and share columns hide, so the rest still fits.
// Shared by the header and every row so the columns line up. Numbers are
// right-aligned; the share column gets extra left padding so "Today" and
// "Share" don't run together. Nothing in a row may refuse to wrap: a cell
// wider than its share would widen that row's column but not the header's.
const ROW_GRID =
  "grid grid-cols-[1.2fr_1fr_1.3fr] md:grid-cols-[1.2fr_1.3fr_1fr_1.5fr_1.1fr] items-center gap-x-4 md:gap-x-6 px-5";

/** The holdings table's column headings. */
export const HoldingsHeaderApi = {
  name: "HoldingsHeader",
  schema: z.object({}),
};

export const HoldingsHeader = createComponentImplementation(HoldingsHeaderApi, () => (
  <div
    className={`${ROW_GRID} mx-2 border border-neutral-800 bg-neutral-950 py-3 text-xs font-semibold uppercase tracking-wider text-neutral-400`}
  >
    <span>Holding</span>
    <span className="hidden md:block">30 days</span>
    <span className="text-right">Value</span>
    <span className="text-right">Today</span>
    <span className="hidden md:block md:pl-4">Share</span>
  </div>
));

/** One holding on one line: name, sparkline, value, today's change, share bar. */
export const HoldingRowApi = {
  name: "HoldingRow",
  schema: z.object({
    ticker: CommonSchemas.DynamicString,
    shares: CommonSchemas.DynamicString,
    points: CommonSchemas.DynamicString,
    sparkTrend: CommonSchemas.DynamicString,
    value: CommonSchemas.DynamicString,
    change: CommonSchemas.DynamicString,
    changeTrend: CommonSchemas.DynamicString,
    share: CommonSchemas.DynamicString,
    sharePct: CommonSchemas.DynamicString,
  }),
};

export const HoldingRow = createComponentImplementation(HoldingRowApi, ({ props }) => {
  const ticker = cleanTicker(props.ticker);
  const raw = Number(props.sharePct);
  const percent = Number.isFinite(raw) ? Math.min(Math.max(raw, 0), 100) : 0;
  const changeColor = TREND_CLASSES[props.changeTrend ?? "flat"] ?? TREND_CLASSES.flat;
  return (
    <div className={`${ROW_GRID} mx-2 border-x border-b border-neutral-800 bg-neutral-900 py-3`}>
      <div className="flex flex-col">
        <span className="font-semibold text-neutral-100">{props.ticker}</span>
        <span className="text-sm text-neutral-400">{props.shares}</span>
        {ticker && (
          // A plain link: it works wherever A2UI puts the row, even outside Next.js's router.
          <a
            href={reportHref(ticker)}
            aria-label={`${ticker} annual report`}
            className="w-fit py-1 text-xs text-sky-300 underline hover:text-sky-200"
          >
            Annual report
          </a>
        )}
      </div>
      <div className="hidden md:block">
        <SparkLine points={props.points} trend={props.sparkTrend} />
      </div>
      <span className="text-right font-mono text-neutral-100">{props.value}</span>
      <span className={`text-right font-mono text-sm ${changeColor}`}>{props.change}</span>
      <div className="hidden items-center gap-3 md:flex md:pl-4">
        <div
          className="h-1.5 flex-1 overflow-hidden rounded-full bg-neutral-800"
          role="meter"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-label="Share of portfolio"
        >
          <div className="h-full rounded-full bg-sky-400" style={{ width: `${percent}%` }} />
        </div>
        <span className="w-14 text-right font-mono text-sm text-neutral-300">{props.share}</span>
      </div>
    </div>
  );
});

/** The top of an AI answer: its title and one-sentence summary. */
export const AnswerCardApi = {
  name: "AnswerCard",
  schema: z.object({
    title: CommonSchemas.DynamicString,
    summary: CommonSchemas.DynamicString,
  }),
};

export const AnswerCard = createComponentImplementation(AnswerCardApi, ({ props }) => (
  <div className="mx-2 mb-4 flex flex-col gap-2 rounded-2xl border border-sky-900 bg-sky-950/40 px-6 py-5">
    <span className="text-xs font-semibold uppercase tracking-wider text-sky-300">
      Every number comes from Portfolens
    </span>
    <h2 className="text-xl font-bold tracking-tight text-neutral-100">{props.title}</h2>
    {props.summary ? <p className="text-neutral-300">{props.summary}</p> : null}
  </div>
));

/**
 * One catalog for the dashboard: the basic components the backend uses,
 * plus Portfolens components. A surface can only name one catalog.
 */
export const portfolensCatalog = new Catalog(
  PORTFOLENS_CATALOG_ID,
  "1.0",
  [
    A2uiText,
    A2uiRow,
    A2uiColumn,
    A2uiCard,
    A2uiDivider,
    A2uiList,
    Change,
    Sparkline,
    AllocationBar,
    Badge,
    StatCard,
    SectionTitle,
    HoldingsHeader,
    HoldingRow,
    AnswerCard,
  ],
  BASIC_FUNCTIONS,
  { themeSchema: BasicCatalogThemeSchema },
);
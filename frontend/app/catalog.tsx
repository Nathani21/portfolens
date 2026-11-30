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

export const Sparkline = createComponentImplementation(SparklineApi, ({ props }) => {
  const values = parsePoints(props.points);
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
  const stroke = SPARK_STROKES[props.trend ?? "flat"] ?? SPARK_STROKES.flat;
  return (
    <svg
      viewBox={`0 -2 ${SPARK_WIDTH} ${SPARK_HEIGHT + 4}`}
      preserveAspectRatio="none"
      className="h-8 w-full px-4"
      role="img"
      aria-label={`Price trend over ${values.length} days: ${props.trend ?? "flat"}`}
    >
      <polyline
        points={coords}
        fill="none"
        className={stroke}
        strokeWidth={1.5}
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
});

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
  ],
  BASIC_FUNCTIONS,
  { themeSchema: BasicCatalogThemeSchema },
);

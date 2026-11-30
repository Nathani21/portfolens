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

/**
 * One catalog for the dashboard: the basic components the backend uses,
 * plus Portfolens components. A surface can only name one catalog.
 */
export const portfolensCatalog = new Catalog(
  PORTFOLENS_CATALOG_ID,
  "1.0",
  [A2uiText, A2uiRow, A2uiColumn, A2uiCard, A2uiDivider, A2uiList, Change],
  BASIC_FUNCTIONS,
  { themeSchema: BasicCatalogThemeSchema },
);

import { describe, expect, test } from "vitest";

import {
  BLOCK_TYPE_FILTERS,
  buildDocumentOutline,
  buildDocumentSections,
  countSurfaceItemsByType,
  filterSurfaceItems,
  formatBlockTypeMeta,
  getSurfaceItemDomKey,
  getVisibleTableBodyRows,
  indexCandidatesByBlock
} from "./parserWorkspace";

function buildSampleSurface() {
  return {
    surface: {
      id: 401,
      surface_key: "body-main",
      surface_type: "body",
      label: "Body",
      logical_order_index: 0
    },
    items: [
      {
        kind: "block",
        block_id: 1001,
        block_type: "heading",
        section_title: "2 giai đoạn: Giành chiếm quyền",
        surface_order_index: 0,
        raw_content: "2 giai đoạn: Giành chiếm quyền",
        normalized_content: "2 giai đoạn: Giành chiếm quyền"
      },
      {
        kind: "block",
        block_id: 1002,
        block_type: "paragraph",
        section_title: "2 giai đoạn: Giành chiếm quyền",
        surface_order_index: 1,
        raw_content: "Là đại biểu cho QHSX mới dựa trên chế độ công hữu.",
        normalized_content: "Là đại biểu cho QHSX mới dựa trên chế độ công hữu."
      },
      {
        kind: "block",
        block_id: 1003,
        block_type: "list_item",
        section_title: "2 giai đoạn: Giành chiếm quyền",
        surface_order_index: 2,
        raw_content: "GCCN + NDLĐ",
        normalized_content: "GCCN + NDLĐ"
      },
      {
        kind: "block",
        block_id: 1004,
        block_type: "heading",
        section_title: "Pricing Schedule",
        surface_order_index: 3,
        raw_content: "Pricing Schedule",
        normalized_content: "Pricing Schedule"
      },
      {
        kind: "table",
        table_id: 501,
        table_key: "tbl-0000",
        surface_order_index: 4,
        row_count: 2
      }
    ],
    tables: [
      {
        id: 501,
        table_key: "tbl-0000",
        header_strategy: "explicit_first_row",
        section_title: "Pricing Schedule",
        columns: [
          { column_key: "item", column_index: 0, header_text: "Deliverable" },
          { column_key: "fee", column_index: 1, header_text: "Monthly Fee" }
        ],
        rows: [
          {
            row_key: "tbl-0000-row-0000",
            row_index: 0,
            is_header_row: true,
            cells: [
              { column_key: "item", column_index: 0, raw_value: "Deliverable", normalized_value: "Deliverable", row_span: 1, col_span: 1 },
              { column_key: "fee", column_index: 1, raw_value: "Monthly Fee", normalized_value: "Monthly Fee", row_span: 1, col_span: 1 }
            ]
          },
          {
            row_key: "tbl-0000-row-0001",
            row_index: 1,
            is_header_row: false,
            cells: [
              { column_key: "item", column_index: 0, raw_value: "Core API Support", normalized_value: "Core API Support", row_span: 1, col_span: 1 },
              { column_key: "fee", column_index: 1, raw_value: "USD 12,500", normalized_value: "USD 12,500", row_span: 1, col_span: 1 }
            ]
          }
        ]
      }
    ]
  };
}

describe("parserWorkspace helpers", () => {
  test("exposes block type filters and short gutter metadata", () => {
    expect(BLOCK_TYPE_FILTERS.map((entry) => entry.key)).toEqual([
      "all",
      "heading",
      "paragraph",
      "list_item",
      "table"
    ]);
    expect(formatBlockTypeMeta("heading")).toEqual({ shortTag: "H", label: "Heading" });
    expect(formatBlockTypeMeta("paragraph")).toEqual({ shortTag: "P", label: "Paragraph" });
    expect(formatBlockTypeMeta("list_item")).toEqual({ shortTag: "LI", label: "List item" });
    expect(formatBlockTypeMeta("table")).toEqual({ shortTag: "TBL", label: "Table" });
    expect(getSurfaceItemDomKey({ kind: "block", block_id: 99 })).toBe("block-99");
    expect(getSurfaceItemDomKey({ kind: "table", table_id: 12 })).toBe("table-12");
  });

  test("groups consecutive blocks under one section without duplicating a matching heading eyebrow", () => {
    const surface = buildSampleSurface();
    const tablesById = Object.fromEntries(surface.tables.map((t) => [t.id, t]));
    const sections = buildDocumentSections(surface.items, tablesById);

    expect(sections).toHaveLength(2);
    expect(sections[0].sectionTitle).toBe("2 giai đoạn: Giành chiếm quyền");
    expect(sections[0].showEyebrow).toBe(false);
    expect(sections[0].items.map((item) => item.block_id)).toEqual([1001, 1002, 1003]);

    expect(sections[1].sectionTitle).toBe("Pricing Schedule");
    expect(sections[1].showEyebrow).toBe(false);
    expect(sections[1].items).toHaveLength(2);
  });

  test("renders a section eyebrow when a surface begins mid-section without a leading heading block", () => {
    const sections = buildDocumentSections([
      {
        kind: "block",
        block_id: 2001,
        block_type: "paragraph",
        section_title: "Indemnification",
        surface_order_index: 0,
        raw_content: "Each party shall indemnify the other."
      },
      {
        kind: "block",
        block_id: 2002,
        block_type: "list_item",
        section_title: "Indemnification",
        surface_order_index: 1,
        raw_content: "Excluding consequential damages."
      }
    ]);

    expect(sections).toHaveLength(1);
    expect(sections[0].sectionTitle).toBe("Indemnification");
    expect(sections[0].showEyebrow).toBe(true);
    expect(sections[0].items).toHaveLength(2);
  });

  test("builds navigable outline entries with item counts and target keys", () => {
    const outline = buildDocumentOutline(buildSampleSurface());

    expect(outline).toEqual([
      {
        key: "section-0",
        title: "2 giai đoạn: Giành chiếm quyền",
        itemCount: 3,
        targetItemKey: "block-1001",
        blockId: 1001,
        tableId: null,
        orderIndex: 0
      },
      {
        key: "section-1",
        title: "Pricing Schedule",
        itemCount: 2,
        targetItemKey: "block-1004",
        blockId: 1004,
        tableId: null,
        orderIndex: 3
      }
    ]);
    expect(buildDocumentOutline(null)).toEqual([]);
    expect(
      buildDocumentOutline({
        items: [
          {
            kind: "block",
            block_id: 1101,
            block_type: "paragraph",
            section_title: null,
            surface_order_index: 0,
            raw_content: "Release Notes"
          }
        ],
        tables: []
      })
    ).toEqual([]);
  });

  test("counts and filters items by block type and search query across prose and table cells", () => {
    const surface = buildSampleSurface();

    expect(countSurfaceItemsByType(surface)).toEqual({
      all: 5,
      heading: 2,
      paragraph: 1,
      list_item: 1,
      table: 1
    });

    expect(filterSurfaceItems(surface, { typeFilter: "list_item" }).map((item) => item.block_id)).toEqual([1003]);
    expect(filterSurfaceItems(surface, { typeFilter: "table" }).map((item) => item.table_id)).toEqual([501]);
    expect(filterSurfaceItems(surface, { searchQuery: "USD 12,500" }).map((item) => item.table_id)).toEqual([501]);
    expect(filterSurfaceItems(surface, { searchQuery: "công hữu" }).map((item) => item.block_id)).toEqual([1002]);
    expect(filterSurfaceItems(surface, { searchQuery: "nonexistent clause" })).toEqual([]);
  });

  test("omits duplicate is_header_row rows from tbody when table columns are populated", () => {
    const table = buildSampleSurface().tables[0];
    const bodyRows = getVisibleTableBodyRows(table);

    expect(bodyRows).toHaveLength(1);
    expect(bodyRows[0].row_key).toBe("tbl-0000-row-0001");

    const headerlessTable = { ...table, columns: [] };
    expect(getVisibleTableBodyRows(headerlessTable)).toHaveLength(2);
  });

  test("indexes requirement candidates by document_block_id and source_block_key fallback", () => {
    const surface = buildSampleSurface();
    const map = indexCandidatesByBlock(
      [
        { id: 1, document_block_id: 1002, source_block_key: "body-main-block-0001", requirement_code: "REQ-001" },
        { id: 2, document_block_id: null, source_block_key: "body-main-block-0002", requirement_code: "REQ-002" }
      ],
      surface.items
    );

    expect(map.get(1002)?.map((c) => c.requirement_code)).toEqual(["REQ-001"]);
    expect(map.get(1003)?.map((c) => c.requirement_code)).toEqual(["REQ-002"]);
  });
});

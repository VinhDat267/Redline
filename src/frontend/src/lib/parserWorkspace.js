export const BLOCK_TYPE_FILTERS = [
  { key: "all", label: "All" },
  { key: "heading", label: "Headings" },
  { key: "paragraph", label: "Paragraphs" },
  { key: "list_item", label: "Lists" },
  { key: "table", label: "Tables" }
];

const BLOCK_TYPE_META = {
  heading: { shortTag: "H", label: "Heading" },
  paragraph: { shortTag: "P", label: "Paragraph" },
  list_item: { shortTag: "LI", label: "List item" },
  table: { shortTag: "TBL", label: "Table" }
};

function normalizeText(value) {
  return String(value ?? "").trim();
}

export function getSurfaceItemDomKey(item) {
  if (!item) {
    return "item-unknown";
  }
  if (item.kind === "table") {
    return `table-${item.table_id ?? item.surface_order_index ?? 0}`;
  }
  return `block-${item.block_id ?? item.surface_order_index ?? 0}`;
}

export function formatBlockTypeMeta(kindOrBlockType) {
  const key = normalizeText(kindOrBlockType).toLowerCase();
  if (BLOCK_TYPE_META[key]) {
    return BLOCK_TYPE_META[key];
  }
  return {
    shortTag: "BLK",
    label: normalizeText(kindOrBlockType) || "Block"
  };
}

export function getVisibleTableBodyRows(table) {
  const rows = Array.isArray(table?.rows) ? table.rows : [];
  const hasColumns = Array.isArray(table?.columns) && table.columns.length > 0;
  if (!hasColumns) {
    return rows;
  }
  return rows.filter((row) => !row?.is_header_row);
}

export function resolveCandidateBlockId(candidate, items = []) {
  if (!candidate) {
    return null;
  }
  if (Number.isInteger(candidate.document_block_id) && candidate.document_block_id > 0) {
    return candidate.document_block_id;
  }
  const sourceKey = normalizeText(candidate.source_block_key);
  const match = sourceKey.match(/block-(\d+)$/i);
  if (!match) {
    return null;
  }
  const orderIndex = Number.parseInt(match[1], 10);
  if (!Number.isInteger(orderIndex)) {
    return null;
  }
  const matchedBlock = (Array.isArray(items) ? items : []).find(
    (item) => item?.kind !== "table" && item?.surface_order_index === orderIndex && Number.isInteger(item?.block_id)
  );
  return matchedBlock?.block_id ?? null;
}

export function indexCandidatesByBlock(candidates = [], items = []) {
  const byBlockId = new Map();
  if (!Array.isArray(candidates) || candidates.length === 0) {
    return byBlockId;
  }
  for (const candidate of candidates) {
    const blockId = resolveCandidateBlockId(candidate, items);
    if (blockId == null) {
      continue;
    }
    const bucket = byBlockId.get(blockId);
    if (bucket) {
      bucket.push(candidate);
    } else {
      byBlockId.set(blockId, [candidate]);
    }
  }
  return byBlockId;
}

export function countSurfaceItemsByType(surfaceDetail) {
  const items = Array.isArray(surfaceDetail?.items) ? surfaceDetail.items : [];
  const counts = {
    all: items.length,
    heading: 0,
    paragraph: 0,
    list_item: 0,
    table: 0
  };
  for (const item of items) {
    if (item?.kind === "table") {
      counts.table += 1;
    } else if (item?.block_type === "heading") {
      counts.heading += 1;
    } else if (item?.block_type === "paragraph") {
      counts.paragraph += 1;
    } else if (item?.block_type === "list_item") {
      counts.list_item += 1;
    }
  }
  return counts;
}

function tableMatchesQuery(item, table, lowerQuery) {
  if (normalizeText(item?.table_key).toLowerCase().includes(lowerQuery)) {
    return true;
  }
  if (!table) {
    return false;
  }
  if (
    normalizeText(table.table_key).toLowerCase().includes(lowerQuery)
    || normalizeText(table.section_title).toLowerCase().includes(lowerQuery)
  ) {
    return true;
  }
  if (Array.isArray(table.columns) && table.columns.some((col) => normalizeText(col?.header_text).toLowerCase().includes(lowerQuery))) {
    return true;
  }
  if (Array.isArray(table.rows)) {
    for (const row of table.rows) {
      if (Array.isArray(row?.cells) && row.cells.some(
        (cell) =>
          normalizeText(cell?.raw_value).toLowerCase().includes(lowerQuery)
          || normalizeText(cell?.normalized_value).toLowerCase().includes(lowerQuery)
      )) {
        return true;
      }
    }
  }
  return false;
}

export function filterSurfaceItems(surfaceDetail, { searchQuery = "", typeFilter = "all" } = {}) {
  const items = Array.isArray(surfaceDetail?.items) ? surfaceDetail.items : [];
  const tables = Array.isArray(surfaceDetail?.tables) ? surfaceDetail.tables : [];
  const tablesById = Object.fromEntries(tables.map((table) => [table.id, table]));
  const lowerQuery = normalizeText(searchQuery).toLowerCase();

  return items.filter((item) => {
    if (typeFilter && typeFilter !== "all") {
      if (typeFilter === "table") {
        if (item?.kind !== "table") {
          return false;
        }
      } else if (item?.kind === "table" || item?.block_type !== typeFilter) {
        return false;
      }
    }

    if (!lowerQuery) {
      return true;
    }

    if (item?.kind === "table") {
      return tableMatchesQuery(item, tablesById[item.table_id], lowerQuery);
    }

    return (
      normalizeText(item?.raw_content).toLowerCase().includes(lowerQuery)
      || normalizeText(item?.normalized_content).toLowerCase().includes(lowerQuery)
      || normalizeText(item?.section_title).toLowerCase().includes(lowerQuery)
      || `#${item?.surface_order_index ?? ""}`.includes(lowerQuery)
    );
  });
}

function getItemSectionTitle(item, tablesById) {
  if (item?.kind === "table") {
    return normalizeText(tablesById?.[item.table_id]?.section_title) || null;
  }
  return normalizeText(item?.section_title) || null;
}

export function buildDocumentSections(items = [], tablesById = {}) {
  if (!Array.isArray(items) || items.length === 0) {
    return [];
  }

  const sections = [];

  for (const item of items) {
    const isHeading = item?.kind !== "table" && item?.block_type === "heading";
    const explicitSection = getItemSectionTitle(item, tablesById);
    const headingText = isHeading ? normalizeText(item?.raw_content) || null : null;
    const resolvedTitle = explicitSection ?? headingText;
    const current = sections[sections.length - 1];

    const shouldStartNewSection =
      !current
      || isHeading
      || resolvedTitle !== current.sectionTitle;

    if (shouldStartNewSection) {
      const headingMatchesTitle =
        isHeading
        && Boolean(resolvedTitle)
        && Boolean(headingText)
        && headingText.toLowerCase() === resolvedTitle.toLowerCase();

      sections.push({
        key: `section-${sections.length}`,
        sectionTitle: resolvedTitle,
        showEyebrow: Boolean(resolvedTitle) && !headingMatchesTitle,
        anchorItemKey: getSurfaceItemDomKey(item),
        items: [item]
      });
    } else {
      current.items.push(item);
    }
  }

  return sections;
}

export function buildDocumentOutline(surfaceDetail) {
  const items = Array.isArray(surfaceDetail?.items) ? surfaceDetail.items : [];
  if (items.length === 0) {
    return [];
  }
  const tables = Array.isArray(surfaceDetail?.tables) ? surfaceDetail.tables : [];
  const tablesById = Object.fromEntries(tables.map((table) => [table.id, table]));
  const sections = buildDocumentSections(items, tablesById);

  return sections
    .map((section) => {
      const anchor = section.items[0];
      const isHeading = anchor?.kind !== "table" && anchor?.block_type === "heading";
      const isTable = anchor?.kind === "table";
      const explicitTitle =
        section.sectionTitle ||
        (isHeading ? normalizeText(anchor?.raw_content) : "") ||
        (isTable ? `Table #${anchor.table_key || anchor.table_id}` : "");
      if (!explicitTitle) {
        return null;
      }
      return {
        key: section.key,
        title: explicitTitle,
        itemCount: section.items.length,
        targetItemKey: section.anchorItemKey,
        blockId: isTable ? null : (anchor?.block_id ?? null),
        tableId: isTable ? (anchor?.table_id ?? null) : null,
        orderIndex: anchor?.surface_order_index ?? 0
      };
    })
    .filter(Boolean);
}

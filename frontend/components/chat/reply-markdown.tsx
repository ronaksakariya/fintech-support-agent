import { createContext, useContext, type ReactNode } from "react";
import { Streamdown, type ExtraProps } from "streamdown";
import { TransactionStatus } from "@/components/account/transaction-status";
import { CopyButton } from "./copy-button";

type Element = NonNullable<ExtraProps["node"]>;
type CellProps = ExtraProps & { children?: ReactNode };
const ColumnHeaders = createContext(new Map<Element, string>());

function elements(node?: Element) {
  return node?.children.filter((part): part is Element => part.type === "element") ?? [];
}

// Only format simple text. Keep links and other rich Markdown intact.
function cellText(node?: Element): string {
  if (!node || node.children.length !== 1) return "";
  const child = node.children[0];
  if (child.type === "text") return child.value.trim();
  if (child.type === "element" && ["strong", "em", "code"].includes(child.tagName)) return cellText(child);
  return "";
}

function ReplyTable({ node, children }: CellProps) {
  const rows = elements(node).flatMap(elements);
  const headings = elements(rows[0]).map(cellText);
  const headers = new Map<Element, string>();
  for (const row of rows) {
    elements(row).forEach((cell, index) => headers.set(cell, headings[index] ?? ""));
  }
  return (
    <ColumnHeaders.Provider value={headers}>
      <div className="reply-table chat-scroll" tabIndex={0} aria-label="Table in reply" role="region">
        <table>{children}</table>
      </div>
    </ColumnHeaders.Provider>
  );
}

const amountHeader = /^(amount|debit|credit|balance|total)\b/i;
const uuid = /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i;

function TableCell({ node, children }: CellProps) {
  const headers = useContext(ColumnHeaders);
  const heading = node && headers.get(node);
  const text = cellText(node);
  if (uuid.test(text)) {
    return (
      <td>
        <span className="inline-flex items-center gap-1 whitespace-nowrap">
          <code title={text} className="text-xs">{text.slice(0, 8)}…{text.slice(-4)}</code>
          <CopyButton value={text} label={`Copy ${heading || "ID"} ${text}`} />
        </span>
      </td>
    );
  }
  if (heading && /\bstatus\b/i.test(heading) && text) {
    return <td><TransactionStatus status={text} /></td>;
  }
  return <td className={heading && amountHeader.test(heading) ? "numeric" : ""}>{children}</td>;
}

const components = {
  img: () => null,
  table: ReplyTable,
  th: ({ node, children }: CellProps) => (
    <th scope="col" className={amountHeader.test(cellText(node)) ? "numeric" : ""}>{children}</th>
  ),
  td: TableCell,
};

export function ReplyMarkdown({ text }: { text: string }) {
  return (
    <Streamdown className="reply-markdown" skipHtml controls={false} components={components}>
      {text}
    </Streamdown>
  );
}

import { FileText } from "lucide-react";
import type { ChatSource } from "@/lib/schemas";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

export function SourceChip({ source }: { source: ChatSource }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          className="inline-flex min-h-11 max-w-full items-start gap-2 rounded-xl border border-border bg-card px-3 py-2 text-left text-xs leading-4 hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
          type="button"
          aria-label={`Citation: ${source.document_title}, ${source.section_title}`}
        >
          <FileText className="mt-0.5 shrink-0 text-primary" aria-hidden="true" size={15} />
          <span className="min-w-0 [overflow-wrap:anywhere]">
            <span className="block font-medium text-primary">{source.section_title}</span>
            <span className="block text-muted-foreground">{source.document_title}</span>
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="rounded-2xl shadow-lg [overflow-wrap:anywhere]">
        <p className="mb-1.5 text-xs font-medium text-muted-foreground">Policy source</p>
        <p className="my-1 text-sm font-semibold">{source.document_title}</p>
        <p className="my-1 text-sm">{source.section_title}</p>
        <details className="mt-3 border-t border-border pt-2.5 text-xs text-muted-foreground">
          <summary>Citation reference</summary>
          <code className="mt-1 block break-all font-mono text-[11px]">{source.chunk_id}</code>
        </details>
      </PopoverContent>
    </Popover>
  );
}

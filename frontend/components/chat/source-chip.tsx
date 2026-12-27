import { FileText } from "lucide-react";
import type { ChatSource } from "@/lib/schemas";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

export function SourceChip({ source }: { source: ChatSource }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          className="inline-flex min-h-9 max-w-full items-center gap-1.5 rounded-xl border border-border bg-card px-3 text-xs leading-4 text-primary hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary [&>span]:overflow-hidden [&>span]:text-ellipsis [&>span]:whitespace-nowrap"
          type="button"
          aria-label={`Citation: ${source.document_title}, ${source.section_title}`}
        >
          <FileText className="shrink-0" aria-hidden="true" size={14} />
          <span>{source.document_title}</span>
          <span aria-hidden="true">·</span>
          <span>{source.section_title}</span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="rounded-2xl shadow-lg [overflow-wrap:anywhere]">
        <p className="mb-1.5 text-xs font-medium text-muted-foreground">Policy source</p>
        <p className="my-1 text-sm font-semibold">{source.document_title}</p>
        <p className="my-1 text-sm">{source.section_title}</p>
        <p className="mb-0 mt-3 border-t border-border pt-2.5 text-[11px] text-muted-foreground">Citation ID <code className="mt-1 block break-all font-mono text-[11px]">{source.chunk_id}</code></p>
      </PopoverContent>
    </Popover>
  );
}

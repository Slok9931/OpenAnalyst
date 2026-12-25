'use client';
import { Table2 } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';

import type { Schemas } from '../api/client';
import { useDatasets } from '../hooks/useDatasets';

const MAX_OTHER_TABLES = 3;
interface Props {
  dataset: Pick<Schemas['DatasetDetailResponse'], 'id' | 'masks_personal_data'>;
  value: string[];
  onChange: (ids: string[]) => void;
}

/** Other datasets that an answer may join with the open one. */
export function TablePicker({ dataset, value, onChange }: Props) {
  // Hidden personal data stays with its own dataset, which the server checks as well.
  const others = (useDatasets().data?.items ?? []).filter((d) => d.id !== dataset.id && !d.masks_personal_data);
  if (dataset.masks_personal_data || others.length === 0) return null;
  const chosen = value.filter((id) => others.some((d) => d.id === id));

  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button type="button" variant="ghost" size="sm" aria-label="Combine with other datasets" className="text-muted-foreground shrink-0 font-normal" />}>
        <Table2 /> <span className="max-sm:sr-only">{chosen.length === 0 ? 'Combine' : chosen.length === 1 ? others.find((d) => d.id === chosen[0])!.name : `${chosen.length} more datasets`}</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="max-h-64 w-auto max-w-72 min-w-56 overflow-y-auto">
        {others.map((d) => (
          <DropdownMenuCheckboxItem key={d.id} closeOnClick={false} checked={chosen.includes(d.id)} disabled={!chosen.includes(d.id) && chosen.length >= MAX_OTHER_TABLES}
            onCheckedChange={(on) => onChange(on ? [...chosen, d.id] : chosen.filter((id) => id !== d.id))}>
            <span className="truncate">{d.name}</span>
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

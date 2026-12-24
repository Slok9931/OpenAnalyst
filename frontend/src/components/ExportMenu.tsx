'use client';
import { useMutation } from '@tanstack/react-query';
import { Download } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';

import { download } from '../api/download';
import { errorMessage } from '../api/errors';
import { printReport } from '../api/print';

interface Item {
  label: string;
  path: string;
  /** The file name if the server sends none. Leave it out to print the report instead. */
  fallback?: string;
}

export function ExportMenu({ items, label = 'Export', size }: { items: Item[]; label?: string; size?: 'lg' }) {
  const save = useMutation({ mutationFn: (item: Item) => (item.fallback ? download(item.path, item.fallback) : printReport(item.path)) });
  return (
    <div className="flex items-center gap-2">
      {save.isError && <p role="alert" className="text-destructive text-sm">{errorMessage(save.error)}</p>}
      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="outline" size={size} disabled={save.isPending} />}><Download /> {label}</DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-auto">
          {items.map((item) => <DropdownMenuItem key={item.label} onClick={() => save.mutate(item)}>{item.label}</DropdownMenuItem>)}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
